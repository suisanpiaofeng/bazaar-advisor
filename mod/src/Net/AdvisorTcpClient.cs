using System.Diagnostics;
using System.Net.Sockets;
using System.Text;
using BazaarAdvisor.Config;
using BazaarAdvisor.Observation;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace BazaarAdvisor.Net;

public sealed class RankedAction
{
    public int ActionId { get; set; }
    public string Cmd { get; set; } = "";
    public double Prob { get; set; }
    public double DeltaWin { get; set; }
    public string Label { get; set; } = "";
}

public sealed class PlacementStep
{
    public string InstanceId { get; set; } = "";
    public string TemplateId { get; set; } = "";
    public string Name { get; set; } = "";
    public string FromSection { get; set; } = "";
    public int FromSocket { get; set; }
    public int ToSocket { get; set; }
    public bool Changed { get; set; }
}

public sealed class AdvisorResult
{
    public bool Connected { get; set; }
    public long FrameSeq { get; set; }
    public string StatusText { get; set; } = "Connecting...";
    public string ActiveModel { get; set; } = "builtin:heuristic";
    public List<string> AvailableModels { get; set; } = new();
    public double WinProb { get; set; }
    public double ExpectedWins { get; set; }
    public double PvpWinProb { get; set; }
    public double LatencyMs { get; set; }
    public List<RankedAction> TopActions { get; set; } = new();
    public bool PlacementChanged { get; set; }
    public List<PlacementStep> RecommendedPlacement { get; set; } = new();
}

public sealed class AdvisorTcpClient : IDisposable
{
    private readonly AdvisorConfig _config;
    private readonly object _lock = new();
    private readonly AutoResetEvent _wake = new(false);
    private readonly Thread _worker;

    private volatile bool _disposed;
    private ObsFrame? _pendingFrame;
    private string? _pendingModelSelect;
    private AdvisorResult _latest = new();
    private Process? _managedServer;
    private DateTime _lastLaunchAttemptUtc = DateTime.MinValue;

    public AdvisorTcpClient(AdvisorConfig config)
    {
        _config = config;
        _worker = new Thread(WorkerLoop)
        {
            IsBackground = true,
            Name = "BazaarAdvisor-TcpClient",
        };
        _worker.Start();
    }

    public AdvisorResult GetLatest()
    {
        lock (_lock)
            return _latest;
    }

    public void EnqueueFrame(ObsFrame frame)
    {
        if (_disposed)
            return;
        lock (_lock)
            _pendingFrame = frame;
        try { _wake.Set(); } catch (ObjectDisposedException) { }
    }

    public void RequestModelSelect(string modelSpec)
    {
        if (_disposed)
            return;
        lock (_lock)
            _pendingModelSelect = modelSpec;
        try { _wake.Set(); } catch (ObjectDisposedException) { }
    }

    private void UpdateStatus(bool connected, string text)
    {
        lock (_lock)
        {
            _latest = new AdvisorResult
            {
                Connected = connected,
                FrameSeq = _latest.FrameSeq,
                StatusText = text,
                ActiveModel = _latest.ActiveModel,
                AvailableModels = _latest.AvailableModels,
                WinProb = _latest.WinProb,
                ExpectedWins = _latest.ExpectedWins,
                PvpWinProb = _latest.PvpWinProb,
                LatencyMs = _latest.LatencyMs,
                TopActions = _latest.TopActions,
                PlacementChanged = _latest.PlacementChanged,
                RecommendedPlacement = _latest.RecommendedPlacement,
            };
        }
    }

    private void WorkerLoop()
    {
        TcpClient? tcp = null;
        NetworkStream? stream = null;

        while (!_disposed)
        {
            ObsFrame? inFlightFrame = null;
            try
            {
                if (tcp == null || !tcp.Connected || stream == null)
                {
                    tcp?.Dispose();
                    tcp = new TcpClient();
                    var ar = tcp.BeginConnect(_config.ServerHost, _config.ServerPort, null, null);
                    bool connectedInTime;
                    try
                    {
                        connectedInTime = ar.AsyncWaitHandle.WaitOne(1500);
                    }
                    finally
                    {
                        ar.AsyncWaitHandle.Close();
                    }
                    if (!connectedInTime)
                    {
                        tcp.Dispose();
                        tcp = null;
                        TryEnsureLocalServer();
                        UpdateStatus(false, $"Offline ({_config.ServerHost}:{_config.ServerPort})");
                        _wake.WaitOne(1500);
                        continue;
                    }
                    tcp.EndConnect(ar);
                    tcp.ReceiveTimeout = 15000;
                    tcp.SendTimeout = 5000;
                    stream = tcp.GetStream();

                    // Handshake
                    var hello = SendAndRecv(
                        stream,
                        new Dictionary<string, object?>
                        {
                            ["op"] = "hello",
                            ["protocol_version"] = 1,
                            ["plugin_version"] = BazaarAdvisorPlugin.PluginVersion,
                            ["hero"] = "",
                        }
                    );
                    if (hello == null || hello.Value<bool?>("ok") != true)
                        throw new IOException("Advisor server handshake failed.");
                    ApplyModelMetadata(hello);
                    UpdateStatus(true, "Connected");

                    if (_config.SelectedModel != "auto")
                    {
                        var sel = SendAndRecv(
                            stream,
                            new Dictionary<string, object?>
                            {
                                ["op"] = "select_model",
                                ["model"] = _config.SelectedModel,
                            }
                        );
                        ApplyModelMetadata(sel);
                    }
                }

                string? modelReq;
                ObsFrame? frame;
                lock (_lock)
                {
                    modelReq = _pendingModelSelect;
                    _pendingModelSelect = null;
                    frame = _pendingFrame;
                    _pendingFrame = null;
                }
                inFlightFrame = frame;

                if (modelReq != null)
                {
                    var resp = SendAndRecv(
                        stream,
                        new Dictionary<string, object?>
                        {
                            ["op"] = "select_model",
                            ["model"] = modelReq,
                        }
                    );
                    ApplyModelMetadata(resp);
                }

                if (frame != null)
                {
                    var resp = SendAndRecv(
                        stream,
                        new Dictionary<string, object?>
                        {
                            ["op"] = "infer",
                            ["lang"] = _config.Language,
                            ["frame"] = frame.ToWireDict(),
                        }
                    );
                    inFlightFrame = null;
                    if (resp != null && resp.Value<bool?>("ok") == true)
                    {
                        var actions = new List<RankedAction>();
                        if (resp["top_actions"] is JArray arr)
                        {
                            foreach (var item in arr)
                            {
                                actions.Add(
                                    new RankedAction
                                    {
                                        ActionId = item.Value<int?>("action_id") ?? 0,
                                        Cmd = item.Value<string>("cmd") ?? "",
                                        Prob = item.Value<double?>("prob") ?? 0.0,
                                        DeltaWin = item.Value<double?>("delta_win") ?? 0.0,
                                        Label = item.Value<string>("label") ?? "",
                                    }
                                );
                            }
                        }

                        var placement = new List<PlacementStep>();
                        if (resp["placement"] is JArray pArr)
                        {
                            foreach (var pItem in pArr)
                            {
                                placement.Add(
                                    new PlacementStep
                                    {
                                        InstanceId = pItem.Value<string>("instance_id") ?? "",
                                        TemplateId = pItem.Value<string>("template_id") ?? "",
                                        Name = pItem.Value<string>("name") ?? "",
                                        FromSection = pItem.Value<string>("from_section") ?? "",
                                        FromSocket = pItem.Value<int?>("from_socket") ?? -1,
                                        ToSocket = pItem.Value<int?>("to_socket") ?? -1,
                                        Changed = pItem.Value<bool?>("changed") ?? false,
                                    }
                                );
                            }
                        }

                        lock (_lock)
                        {
                            _latest = new AdvisorResult
                            {
                                Connected = true,
                                FrameSeq = frame.FrameSeq,
                                StatusText = "Connected",
                                ActiveModel = resp.Value<string>("model") ?? _latest.ActiveModel,
                                AvailableModels = _latest.AvailableModels,
                                WinProb = resp.Value<double?>("win_prob") ?? 0.0,
                                ExpectedWins = resp.Value<double?>("expected_wins") ?? 0.0,
                                PvpWinProb = resp.Value<double?>("pvp_win_prob") ?? 0.0,
                                LatencyMs = resp.Value<double?>("latency_ms") ?? 0.0,
                                TopActions = actions,
                                PlacementChanged = resp.Value<bool?>("placement_changed") ?? false,
                                RecommendedPlacement = placement,
                            };
                        }
                    }
                }
                else
                {
                    _wake.WaitOne(200);
                }
            }
            catch
            {
                if (inFlightFrame != null)
                {
                    lock (_lock)
                        _pendingFrame ??= inFlightFrame;
                }
                tcp?.Dispose();
                tcp = null;
                stream = null;
                TryEnsureLocalServer();
                UpdateStatus(false, "Reconnecting...");
                if (!_disposed)
                    _wake.WaitOne(1500);
            }
        }

        tcp?.Dispose();
    }

    private void ApplyModelMetadata(JObject? resp)
    {
        if (resp == null || resp.Value<bool?>("ok") != true)
            return;

        var models = new List<string> { "auto" };
        if (resp["available_models"] is JArray arr)
        {
            foreach (var m in arr)
            {
                var file = m.Value<string>("file");
                if (!string.IsNullOrEmpty(file) && !models.Contains(file))
                    models.Add(file);
            }
        }

        lock (_lock)
        {
            _latest = new AdvisorResult
            {
                Connected = _latest.Connected,
                FrameSeq = _latest.FrameSeq,
                StatusText = _latest.StatusText,
                ActiveModel = resp.Value<string>("active_model") ?? _latest.ActiveModel,
                AvailableModels = models,
                WinProb = _latest.WinProb,
                ExpectedWins = _latest.ExpectedWins,
                PvpWinProb = _latest.PvpWinProb,
                LatencyMs = _latest.LatencyMs,
                TopActions = _latest.TopActions,
                PlacementChanged = _latest.PlacementChanged,
                RecommendedPlacement = _latest.RecommendedPlacement,
            };
        }
    }

    private static JObject SendAndRecv(NetworkStream stream, Dictionary<string, object?> payload)
    {
        var bytes = Encoding.UTF8.GetBytes(JsonConvert.SerializeObject(payload, Formatting.None));
        var header = new byte[4];
        header[0] = (byte)((bytes.Length >> 24) & 0xFF);
        header[1] = (byte)((bytes.Length >> 16) & 0xFF);
        header[2] = (byte)((bytes.Length >> 8) & 0xFF);
        header[3] = (byte)(bytes.Length & 0xFF);
        stream.Write(header, 0, 4);
        stream.Write(bytes, 0, bytes.Length);
        stream.Flush();

        var respHeader = ReadExact(stream, 4);
        if (respHeader == null)
            throw new IOException("EOF while reading response header.");
        int len =
            (respHeader[0] << 24)
            | (respHeader[1] << 16)
            | (respHeader[2] << 8)
            | respHeader[3];
        if (len <= 0 || len > 8 * 1024 * 1024)
            throw new IOException($"Invalid response frame length: {len}");
        var respBytes = ReadExact(stream, len);
        if (respBytes == null)
            throw new IOException("EOF while reading response payload.");
        return JObject.Parse(Encoding.UTF8.GetString(respBytes));
    }

    private static byte[]? ReadExact(NetworkStream stream, int count)
    {
        var buf = new byte[count];
        int offset = 0;
        while (offset < count)
        {
            int n = stream.Read(buf, offset, count - offset);
            if (n <= 0)
                return null;
            offset += n;
        }
        return buf;
    }

    private void TryEnsureLocalServer()
    {
        if (!_config.AutoStartServer)
            return;
        if (_config.ServerHost != "127.0.0.1" && _config.ServerHost != "localhost")
            return;
        if (_managedServer != null && !_managedServer.HasExited)
            return;
        if ((DateTime.UtcNow - _lastLaunchAttemptUtc).TotalSeconds < 12.0)
            return;
        _lastLaunchAttemptUtc = DateTime.UtcNow;

        try
        {
            var pluginDir = Path.GetDirectoryName(typeof(BazaarAdvisorPlugin).Assembly.Location);
            if (string.IsNullOrEmpty(pluginDir))
                return;
            var serverPy = Path.Combine(pluginDir, "server", "advisor_server.py");
            var vocabDir = Path.Combine(pluginDir, "vocab");
            if (!File.Exists(serverPy))
                return;

            var args =
                $"-B \"{serverPy}\" --host 127.0.0.1 --port {_config.ServerPort} "
                + $"--vocab-dir \"{vocabDir}\" --models-dir \"{AdvisorConfig.ModelsDir}\"";

            var candidates = new List<string>();
            if (!string.IsNullOrWhiteSpace(_config.PythonPath) && _config.PythonPath.Trim() != "python")
                candidates.Add(_config.PythonPath.Trim());
            var envPy = Environment.GetEnvironmentVariable("BAZAAR_ADVISOR_PYTHON");
            if (!string.IsNullOrWhiteSpace(envPy) && !candidates.Contains(envPy.Trim()))
                candidates.Add(envPy.Trim());
            var localVenvPy = Path.Combine(AdvisorConfig.UserDataRoot, "venv", "Scripts", "python.exe");
            if (File.Exists(localVenvPy) && !candidates.Contains(localVenvPy))
                candidates.Add(localVenvPy);
            if (!candidates.Contains("py"))
                candidates.Add("py");
            if (!candidates.Contains("python"))
                candidates.Add("python");

            foreach (var exe in candidates)
            {
                try
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = exe,
                        Arguments = args,
                        WorkingDirectory = pluginDir,
                        CreateNoWindow = true,
                        UseShellExecute = false,
                    };
                    var proc = Process.Start(psi);
                    if (proc != null)
                    {
                        // Verify candidate did not exit immediately (e.g. Windows Store python alias)
                        if (proc.WaitForExit(400))
                        {
                            proc.Dispose();
                            continue;
                        }
                        _managedServer?.Dispose();
                        _managedServer = proc;
                        return;
                    }
                }
                catch
                {
                    // Try next python launcher candidate
                }
            }
        }
        catch
        {
            // Never disrupt game thread on auto-launch error
        }
    }

    public void Dispose()
    {
        if (_disposed)
            return;
        _disposed = true;
        try { _wake.Set(); } catch (ObjectDisposedException) { }
        try { _worker.Join(500); } catch { }
        try
        {
            if (_managedServer != null)
            {
                if (!_managedServer.HasExited)
                    _managedServer.Kill();
                _managedServer.Dispose();
                _managedServer = null;
            }
        }
        catch
        {
            // Ignore shutdown race
        }
        try { _wake.Dispose(); } catch { }
    }
}

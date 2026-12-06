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

public sealed class AdvisorResult
{
    public bool Connected { get; set; }
    public string StatusText { get; set; } = "Connecting...";
    public string ActiveModel { get; set; } = "builtin:heuristic";
    public List<string> AvailableModels { get; set; } = new();
    public double WinProb { get; set; }
    public double ExpectedWins { get; set; }
    public double PvpWinProb { get; set; }
    public double LatencyMs { get; set; }
    public List<RankedAction> TopActions { get; set; } = new();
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
        lock (_lock)
            _pendingFrame = frame;
        _wake.Set();
    }

    public void RequestModelSelect(string modelSpec)
    {
        lock (_lock)
            _pendingModelSelect = modelSpec;
        _wake.Set();
    }

    private void UpdateStatus(bool connected, string text)
    {
        lock (_lock)
        {
            _latest = new AdvisorResult
            {
                Connected = connected,
                StatusText = text,
                ActiveModel = _latest.ActiveModel,
                AvailableModels = _latest.AvailableModels,
                WinProb = _latest.WinProb,
                ExpectedWins = _latest.ExpectedWins,
                PvpWinProb = _latest.PvpWinProb,
                LatencyMs = _latest.LatencyMs,
                TopActions = _latest.TopActions,
            };
        }
    }

    private void WorkerLoop()
    {
        TcpClient? tcp = null;
        NetworkStream? stream = null;

        while (!_disposed)
        {
            try
            {
                if (tcp == null || !tcp.Connected || stream == null)
                {
                    tcp?.Dispose();
                    tcp = new TcpClient();
                    var ar = tcp.BeginConnect(_config.ServerHost, _config.ServerPort, null, null);
                    if (!ar.AsyncWaitHandle.WaitOne(1500))
                    {
                        tcp.Dispose();
                        tcp = null;
                        UpdateStatus(false, $"Offline ({_config.ServerHost}:{_config.ServerPort})");
                        _wake.WaitOne(1500);
                        continue;
                    }
                    tcp.EndConnect(ar);
                    tcp.ReceiveTimeout = 3000;
                    tcp.SendTimeout = 3000;
                    stream = tcp.GetStream();

                    // Handshake
                    var hello = SendAndRecv(
                        stream,
                        new Dictionary<string, object?>
                        {
                            ["op"] = "hello",
                            ["protocol_version"] = 1,
                            ["plugin_version"] = "0.1.0",
                            ["hero"] = "",
                        }
                    );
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
                            ["frame"] = frame.ToWireDict(),
                        }
                    );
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

                        lock (_lock)
                        {
                            _latest = new AdvisorResult
                            {
                                Connected = true,
                                StatusText = "Connected",
                                ActiveModel = resp.Value<string>("model") ?? _latest.ActiveModel,
                                AvailableModels = _latest.AvailableModels,
                                WinProb = resp.Value<double?>("win_prob") ?? 0.0,
                                ExpectedWins = resp.Value<double?>("expected_wins") ?? 0.0,
                                PvpWinProb = resp.Value<double?>("pvp_win_prob") ?? 0.0,
                                LatencyMs = resp.Value<double?>("latency_ms") ?? 0.0,
                                TopActions = actions,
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
                tcp?.Dispose();
                tcp = null;
                stream = null;
                UpdateStatus(false, "Reconnecting...");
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
            _latest.ActiveModel = resp.Value<string>("active_model") ?? _latest.ActiveModel;
            _latest.AvailableModels = models;
        }
    }

    private static JObject? SendAndRecv(NetworkStream stream, Dictionary<string, object?> payload)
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
            return null;
        int len =
            (respHeader[0] << 24)
            | (respHeader[1] << 16)
            | (respHeader[2] << 8)
            | respHeader[3];
        if (len <= 0 || len > 8 * 1024 * 1024)
            return null;
        var respBytes = ReadExact(stream, len);
        if (respBytes == null)
            return null;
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

    public void Dispose()
    {
        _disposed = true;
        _wake.Set();
    }
}

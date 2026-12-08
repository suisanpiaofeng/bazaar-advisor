using System.Collections.Concurrent;
using BazaarAdvisor.Config;
using BazaarAdvisor.Observation;
using Newtonsoft.Json;

namespace BazaarAdvisor.Recording;

public sealed class TrajectoryRecorder : IDisposable
{
    private readonly BlockingCollection<(string FilePath, string Line)> _queue = new(2048);
    private readonly Thread _writerThread;
    private readonly AdvisorConfig _config;
    private volatile bool _disposed;
    private string? _activeFilePath;

    public static TrajectoryRecorder? Instance { get; private set; }

    public TrajectoryRecorder(AdvisorConfig config)
    {
        _config = config;
        Instance = this;
        _writerThread = new Thread(WriterLoop)
        {
            IsBackground = true,
            Name = "BazaarAdvisor-Recorder",
        };
        _writerThread.Start();
    }

    public void RecordCommand(string methodName, Dictionary<string, object?> args, ObsFrame? preState)
    {
        if (_disposed || !_config.RecordTrajectories)
            return;

        if (methodName == "SendInitializeRun" || _activeFilePath == null)
        {
            var hero = preState?.Hero;
            if (string.IsNullOrEmpty(hero) || hero == "Common")
            {
                if (args.TryGetValue("selectedHero", out var selected) && selected is string sh && !string.IsNullOrEmpty(sh))
                    hero = sh;
            }
            if (string.IsNullOrEmpty(hero))
                hero = "Unknown";
            var stamp = DateTime.UtcNow.ToString("yyyyMMdd_HHmmss");
            _activeFilePath = Path.Combine(
                AdvisorConfig.RecordingsDir,
                $"run_{stamp}_{hero}.jsonl"
            );
        }

        var entry = new Dictionary<string, object?>
        {
            ["ts_ms"] = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
            ["command"] = methodName,
            ["args"] = args,
            ["pre_state"] = preState?.ToWireDict(),
        };

        try
        {
            var path = _activeFilePath;
            if (string.IsNullOrEmpty(path))
                return;
            var line = JsonConvert.SerializeObject(entry, Formatting.None);
            _queue.TryAdd((path, line));
        }
        catch
        {
            // Never disrupt game command execution
        }
    }

    private void WriterLoop()
    {
        foreach (var (path, line) in _queue.GetConsumingEnumerable())
        {
            try
            {
                if (string.IsNullOrEmpty(path))
                    continue;
                Directory.CreateDirectory(AdvisorConfig.RecordingsDir);
                File.AppendAllText(path, line + Environment.NewLine);
            }
            catch
            {
                // Best-effort local recording
            }
        }
    }

    public void Dispose()
    {
        if (_disposed)
            return;
        _disposed = true;
        _queue.CompleteAdding();
        try { _writerThread.Join(1000); } catch { }
        if (Instance == this)
            Instance = null;
    }
}

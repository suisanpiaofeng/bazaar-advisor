using Newtonsoft.Json;

namespace BazaarAdvisor.Config;

public sealed class AdvisorConfig
{
    public string ServerHost { get; set; } = "127.0.0.1";
    public int ServerPort { get; set; } = 47900;
    public bool AutoStartServer { get; set; } = true;
    public string PythonPath { get; set; } = "python";
    public string SelectedModel { get; set; } = "auto";
    public string Language { get; set; } = "zh-CN";
    public bool HighlightBestAction { get; set; } = true;
    public bool RecordTrajectories { get; set; } = true;
    public bool HudVisible { get; set; } = true;
    public float HudX { get; set; } = 24f;
    public float HudY { get; set; } = 110f;
    public int ScanIntervalMs { get; set; } = 250;

    public static string UserDataRoot =>
        Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "BazaarAdvisor"
        );

    public static string ModelsDir => Path.Combine(UserDataRoot, "models");
    public static string RecordingsDir => Path.Combine(UserDataRoot, "recordings");
    public static string ConfigPath => Path.Combine(UserDataRoot, "config.json");

    public static AdvisorConfig LoadOrCreate()
    {
        Directory.CreateDirectory(UserDataRoot);
        Directory.CreateDirectory(ModelsDir);
        Directory.CreateDirectory(RecordingsDir);

        if (File.Exists(ConfigPath))
        {
            try
            {
                var json = File.ReadAllText(ConfigPath);
                var cfg = JsonConvert.DeserializeObject<AdvisorConfig>(json);
                if (cfg != null)
                    return cfg;
            }
            catch
            {
                // Fall back to defaults on corrupted config
            }
        }

        var fresh = new AdvisorConfig();
        fresh.Save();
        return fresh;
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(UserDataRoot);
            File.WriteAllText(ConfigPath, JsonConvert.SerializeObject(this, Formatting.Indented));
        }
        catch
        {
            // Never crash game thread on disk error
        }
    }
}

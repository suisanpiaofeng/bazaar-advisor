using BazaarAdvisor.Config;
using BazaarAdvisor.Net;
using BazaarAdvisor.Patches;
using BazaarAdvisor.Recording;
using BazaarAdvisor.UI;
using BazaarPlusPlus;
using BepInEx;
using HarmonyLib;
using UnityEngine;

namespace BazaarAdvisor;

[BepInPlugin(PluginGuid, PluginName, PluginVersion)]
[BepInDependency(BppPluginMetadata.Guid, BepInDependency.DependencyFlags.SoftDependency)]
public sealed class BazaarAdvisorPlugin : BaseUnityPlugin
{
    public const string PluginGuid = "com.bazaaradvisor.mod";
    public const string PluginName = "BazaarAdvisor";
    public const string PluginVersion = "0.1.0";

    private Harmony? _harmony;
    private AdvisorConfig? _config;
    private TrajectoryRecorder? _recorder;
    private AdvisorTcpClient? _client;
    private GameObject? _hostObject;
    private bool _cleanedUp;

    private void Awake()
    {
        _config = AdvisorConfig.LoadOrCreate();
        _recorder = new TrajectoryRecorder(_config);
        _client = new AdvisorTcpClient(_config);

        _harmony = new Harmony(PluginGuid);
        try
        {
            _harmony.CreateClassProcessor(typeof(CommandRecordPatch)).Patch();
            Logger.LogInfo("[BazaarAdvisor] CommandRecordPatch applied.");
        }
        catch (Exception ex)
        {
            Logger.LogWarning($"[BazaarAdvisor] CommandRecordPatch failed (non-fatal): {ex.Message}");
        }

        _hostObject = new GameObject("BazaarAdvisorHost");
        DontDestroyOnLoad(_hostObject);
        var hud = _hostObject.AddComponent<AdvisorHud>();
        hud.Initialize(_config, _client);

        Logger.LogInfo(
            $"[BazaarAdvisor] v{PluginVersion} ready. Models={AdvisorConfig.ModelsDir}, Recordings={AdvisorConfig.RecordingsDir}"
        );
    }

    private void OnApplicationQuit() => Cleanup();

    private void OnDestroy() => Cleanup();

    private void Cleanup()
    {
        if (_cleanedUp)
            return;
        _cleanedUp = true;
        _config?.Save();
        _client?.Dispose();
        _recorder?.Dispose();
        _harmony?.UnpatchSelf();
        if (_hostObject != null)
        {
            Destroy(_hostObject);
            _hostObject = null;
        }
    }
}

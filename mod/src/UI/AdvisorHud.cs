using System.Diagnostics;
using BazaarAdvisor.Config;
using BazaarAdvisor.Net;
using BazaarAdvisor.Observation;
using UnityEngine;

namespace BazaarAdvisor.UI;

public sealed class AdvisorHud : MonoBehaviour
{
    private AdvisorConfig _config = null!;
    private AdvisorTcpClient _client = null!;
    private Rect _windowRect;
    private bool _showSettings;
    private float _nextScanTime;
    private string _lastSignature = "";
    private ObsFrame? _lastFrame;

    public void Initialize(AdvisorConfig config, AdvisorTcpClient client)
    {
        _config = config;
        _client = client;
        _windowRect = new Rect(config.HudX, config.HudY, 340f, 320f);
    }

    private void Update()
    {
        if (Input.GetKeyDown(KeyCode.F8))
        {
            _config.HudVisible = !_config.HudVisible;
            _config.Save();
        }
        if (Input.GetKeyDown(KeyCode.F11))
        {
            _showSettings = !_showSettings;
            if (_showSettings)
                _config.HudVisible = true;
        }

        if (Time.unscaledTime < _nextScanTime)
            return;
        _nextScanTime = Time.unscaledTime + Math.Max(_config.ScanIntervalMs, 100) / 1000f;

        var frame = StateCollector.TryCapture();
        if (frame == null)
            return;

        _lastFrame = frame;
        var sig = frame.ComputeSignature();
        if (sig != _lastSignature)
        {
            _lastSignature = sig;
            _client.EnqueueFrame(frame);
        }
    }

    private void OnGUI()
    {
        if (!_config.HudVisible)
            return;

        _windowRect = GUI.Window(
            947900,
            _windowRect,
            DrawWindow,
            "BazaarAdvisor v0.1  [F8 Hide | F11 Models]"
        );

        if (
            Math.Abs(_windowRect.x - _config.HudX) > 2f
            || Math.Abs(_windowRect.y - _config.HudY) > 2f
        )
        {
            _config.HudX = _windowRect.x;
            _config.HudY = _windowRect.y;
        }
    }

    private void DrawWindow(int id)
    {
        var res = _client.GetLatest();

        GUILayout.BeginVertical();
        GUILayout.Label($"Server: {res.StatusText}  |  Model: {res.ActiveModel}");

        if (_lastFrame != null)
        {
            GUILayout.Label(
                $"{_lastFrame.Hero}  D{_lastFrame.Day}H{_lastFrame.Hour}  "
                    + $"W:{_lastFrame.Victories} L:{_lastFrame.Losses}  Gold:{_lastFrame.Gold}  [{_lastFrame.Phase}]"
            );
        }
        else
        {
            GUILayout.Label("Waiting for active run...");
        }

        if (res.Connected)
        {
            GUILayout.Label(
                $"P(10-Win): {res.WinProb * 100:F1}%  |  ExpWins: {res.ExpectedWins:F1}  |  PvP: {res.PvpWinProb * 100:F1}%  ({res.LatencyMs:F1}ms)"
            );
            GUILayout.Space(6);
            GUILayout.Label("Top Recommendations:");
            int rank = 1;
            foreach (var act in res.TopActions.Take(6))
            {
                GUILayout.Label(
                    $"#{rank++} [{act.Prob * 100,5:F1}%] {act.Label}  (Δ{act.DeltaWin * 100:+0.0;-0.0}%)"
                );
            }
        }

        if (_showSettings)
        {
            GUILayout.Space(8);
            GUILayout.Label("--- Settings & Models ---");
            bool rec = GUILayout.Toggle(_config.RecordTrajectories, "Record Trajectories (JSONL)");
            if (rec != _config.RecordTrajectories)
            {
                _config.RecordTrajectories = rec;
                _config.Save();
            }

            if (GUILayout.Button("Open Models Folder"))
            {
                try
                {
                    Process.Start("explorer.exe", AdvisorConfig.ModelsDir);
                }
                catch { }
            }

            GUILayout.Label("Select Model:");
            foreach (var m in res.AvailableModels)
            {
                var mark = m == _config.SelectedModel ? "* " : "  ";
                if (GUILayout.Button($"{mark}{m}"))
                {
                    _config.SelectedModel = m;
                    _config.Save();
                    _client.RequestModelSelect(m);
                }
            }
        }

        GUILayout.EndVertical();
        GUI.DragWindow(new Rect(0, 0, 10000, 24));
    }
}

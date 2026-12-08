using System.Diagnostics;
using BazaarAdvisor.Config;
using BazaarAdvisor.Net;
using BazaarAdvisor.Observation;
using UnityEngine;
using UnityEngine.InputSystem;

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
    private bool _posDirty;
    private float _lastDragTime;
    private int _lastDisplayedActionCount = -1;
    private int _lastDisplayedPlacementCount = -1;

    private readonly ActionHighlighter _highlighter = new();
    private Texture2D? _bgTex;
    private Font? _cjkFont;
    private GUIStyle? _windowStyle;
    private GUIStyle? _labelStyle;
    private GUIStyle? _titleStyle;
    private GUIStyle? _mutedStyle;
    private GUIStyle? _buttonStyle;
    private GUIStyle? _toggleStyle;

    private bool IsZh => _config.Language.StartsWith("zh", StringComparison.OrdinalIgnoreCase);

    public void Initialize(AdvisorConfig config, AdvisorTcpClient client)
    {
        _config = config;
        _client = client;
        _windowRect = new Rect(config.HudX, config.HudY, 370f, 0f);
    }

    private void Update()
    {
        try
        {
            var kb = Keyboard.current;
            if (kb != null)
            {
                if (kb.f9Key.wasPressedThisFrame)
                {
                    _config.HudVisible = !_config.HudVisible;
                    _config.Save();
                }
                if (kb.f10Key.wasPressedThisFrame)
                {
                    _showSettings = !_showSettings;
                    _windowRect.height = 0f;
                    if (_showSettings)
                        _config.HudVisible = true;
                }
            }
        }
        catch
        {
            // Never let input polling block state collection
        }

        if (_posDirty && Time.unscaledTime - _lastDragTime > 1.0f)
        {
            _posDirty = false;
            _config.Save();
        }

        if (Time.unscaledTime < _nextScanTime)
            return;
        _nextScanTime = Time.unscaledTime + Math.Max(_config.ScanIntervalMs, 100) / 1000f;

        var frame = StateCollector.TryCapture();
        if (frame == null)
        {
            if (_lastFrame != null)
            {
                _lastFrame = null;
                _lastSignature = "";
                _highlighter.Invalidate();
                _windowRect.height = 0f;
            }
            return;
        }

        var sig = frame.ComputeSignature();
        if (sig != _lastSignature)
        {
            _lastFrame = frame;
            _lastSignature = sig;
            _client.EnqueueFrame(frame);
        }
    }

    private void EnsureStyles()
    {
        if (_bgTex == null)
        {
            _bgTex = new Texture2D(1, 1, TextureFormat.RGBA32, false)
            {
                hideFlags = HideFlags.HideAndDontSave,
            };
            _bgTex.SetPixel(0, 0, new Color(0.08f, 0.10f, 0.14f, 0.90f));
            _bgTex.Apply();
        }

        if (_cjkFont == null)
        {
            try
            {
                _cjkFont = Font.CreateDynamicFontFromOSFont(
                    new[] { "Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "Arial" },
                    13
                );
                if (_cjkFont != null)
                    _cjkFont.hideFlags = HideFlags.HideAndDontSave;
            }
            catch
            {
                _cjkFont = null;
            }
        }

        if (_windowStyle == null)
        {
            _windowStyle = new GUIStyle(GUI.skin.window)
            {
                padding = new RectOffset(10, 10, 24, 10),
                fontSize = 13,
                fontStyle = FontStyle.Bold,
                font = _cjkFont,
            };
            _windowStyle.normal.background = _bgTex;
            _windowStyle.onNormal.background = _bgTex;
            _windowStyle.normal.textColor = new Color(0.92f, 0.95f, 1.0f);
            _windowStyle.onNormal.textColor = _windowStyle.normal.textColor;
        }

        if (_labelStyle == null)
        {
            _labelStyle = new GUIStyle(GUI.skin.label)
            {
                fontSize = 13,
                wordWrap = true,
                richText = true,
                font = _cjkFont,
            };
            _labelStyle.normal.textColor = new Color(0.93f, 0.95f, 0.98f);
        }

        if (_titleStyle == null)
        {
            _titleStyle = new GUIStyle(_labelStyle)
            {
                fontStyle = FontStyle.Bold,
            };
            _titleStyle.normal.textColor = new Color(0.45f, 0.85f, 1.0f);
        }

        if (_mutedStyle == null)
        {
            _mutedStyle = new GUIStyle(_labelStyle)
            {
                fontSize = 12,
            };
            _mutedStyle.normal.textColor = new Color(0.72f, 0.78f, 0.86f);
        }

        if (_buttonStyle == null)
        {
            _buttonStyle = new GUIStyle(GUI.skin.button)
            {
                fontSize = 12,
                font = _cjkFont,
            };
        }

        if (_toggleStyle == null)
        {
            _toggleStyle = new GUIStyle(GUI.skin.toggle)
            {
                fontSize = 12,
                font = _cjkFont,
            };
        }
    }

    private void OnGUI()
    {
        EnsureStyles();
        var latest = _client.GetLatest();
        _highlighter.UpdateAndDraw(_lastFrame, latest, _config.HighlightBestAction, IsZh, _cjkFont);

        if (!_config.HudVisible)
            return;

        int dispActCount = (latest.Connected && _lastFrame != null) ? Math.Min(latest.TopActions.Count, 6) : 0;
        int dispPlaceCount = (latest.Connected && _lastFrame != null && latest.PlacementChanged)
            ? Math.Min(latest.RecommendedPlacement.Count(p => p.Changed), 4)
            : 0;
        if (dispActCount != _lastDisplayedActionCount || dispPlaceCount != _lastDisplayedPlacementCount)
        {
            _lastDisplayedActionCount = dispActCount;
            _lastDisplayedPlacementCount = dispPlaceCount;
            _windowRect.height = 0f;
        }

        var winTitle = IsZh
            ? $"BazaarAdvisor v{BazaarAdvisorPlugin.PluginVersion}  [F9 隐藏 | F10 设置]"
            : $"BazaarAdvisor v{BazaarAdvisorPlugin.PluginVersion}  [F9 Hide | F10 Models]";

        _windowRect = GUILayout.Window(
            947900,
            _windowRect,
            DrawWindow,
            winTitle,
            _windowStyle!,
            GUILayout.Width(370f)
        );

        // Keep window inside screen bounds
        _windowRect.x = Mathf.Clamp(_windowRect.x, 0f, Math.Max(0f, Screen.width - _windowRect.width));
        _windowRect.y = Mathf.Clamp(_windowRect.y, 0f, Math.Max(0f, Screen.height - 60f));

        if (
            Math.Abs(_windowRect.x - _config.HudX) > 2f
            || Math.Abs(_windowRect.y - _config.HudY) > 2f
        )
        {
            _config.HudX = _windowRect.x;
            _config.HudY = _windowRect.y;
            _posDirty = true;
            _lastDragTime = Time.unscaledTime;
        }
    }

    private string LocalizeStatus(string statusText)
    {
        if (!IsZh)
            return statusText;
        if (statusText == "Connected")
            return "已连接";
        if (statusText == "Connecting...")
            return "连接中...";
        if (statusText == "Reconnecting...")
            return "重连中...";
        if (statusText.StartsWith("Offline"))
            return statusText.Replace("Offline", "未连接");
        return statusText;
    }

    private string LocalizeHero(string hero)
    {
        if (!IsZh)
            return hero;
        return hero switch
        {
            "Dooley" => "多利",
            "Vanessa" => "瓦妮莎",
            "Pygmalien" => "皮格马利翁",
            "Mak" => "马克",
            "Jules" => "朱尔斯",
            "Stelle" => "斯黛尔",
            "Karnok" => "卡诺克",
            "Common" => "通用",
            _ => hero,
        };
    }

    private string LocalizePhase(string phase)
    {
        if (!IsZh)
            return phase;
        return phase switch
        {
            "RunState" => "局内",
            "Shop" => "商店",
            "ShopOrEvent" => "商店/事件",
            "EncounterSelect" => "选择遭遇",
            "PvESelect" => "选择野怪",
            "PvPPrep" => "PvP备战",
            "Pedestal" => "祭坛",
            "StartRun" => "开局选择",
            "LevelUp" => "升级奖励",
            "Fates" => "命运",
            "Combat" => "战斗",
            "Done" => "结束",
            _ => phase,
        };
    }

    private string LocalizeModelName(string model)
    {
        if (!IsZh)
            return model;
        return model switch
        {
            "auto" => "自动匹配 (auto)",
            "builtin:heuristic" => "内置规则基线",
            _ => model,
        };
    }

    private void DrawWindow(int id)
    {
        var res = _client.GetLatest();

        GUILayout.BeginVertical();

        GUILayout.BeginHorizontal();
        var statusColor = res.Connected ? "#6EE7B7" : "#FCA5A5";
        var statusDisp = LocalizeStatus(res.StatusText);
        var modelDisp = LocalizeModelName(res.ActiveModel);
        GUILayout.Label(
            $"<color={statusColor}>{statusDisp}</color>  |  {modelDisp}",
            _mutedStyle!
        );
        var settingsBtn = _showSettings ? (IsZh ? "收起" : "Close") : (IsZh ? "设置" : "Models");
        var hideBtn = IsZh ? "隐藏" : "Hide";
        if (GUILayout.Button(settingsBtn, _buttonStyle!, GUILayout.Width(52f)))
        {
            _showSettings = !_showSettings;
            _windowRect.height = 0f;
        }
        if (GUILayout.Button(hideBtn, _buttonStyle!, GUILayout.Width(46f)))
        {
            _config.HudVisible = false;
            _config.Save();
        }
        GUILayout.EndHorizontal();

        if (_lastFrame != null)
        {
            if (IsZh)
            {
                GUILayout.Label(
                    $"{LocalizeHero(_lastFrame.Hero)}  第{_lastFrame.Day}天 {_lastFrame.Hour}时  "
                        + $"胜:{_lastFrame.Victories} 负:{_lastFrame.Losses}  金币:{_lastFrame.Gold}  [{LocalizePhase(_lastFrame.Phase)}]",
                    _titleStyle!
                );
            }
            else
            {
                GUILayout.Label(
                    $"{_lastFrame.Hero}  D{_lastFrame.Day}H{_lastFrame.Hour}  "
                        + $"W:{_lastFrame.Victories} L:{_lastFrame.Losses}  Gold:{_lastFrame.Gold}  [{_lastFrame.Phase}]",
                    _titleStyle!
                );
            }
        }
        else
        {
            GUILayout.Label(IsZh ? "等待进入对局..." : "Waiting for active run...", _mutedStyle!);
        }

        if (res.Connected && _lastFrame != null)
        {
            var metricsLine = IsZh
                ? $"十胜率: {res.WinProb * 100:F1}%  |  预计胜场: {res.ExpectedWins:F1}  |  PvP胜率: {res.PvpWinProb * 100:F1}%  ({res.LatencyMs:F1}ms)"
                : $"P(10-Win): {res.WinProb * 100:F1}%  |  ExpWins: {res.ExpectedWins:F1}  |  PvP: {res.PvpWinProb * 100:F1}%  ({res.LatencyMs:F1}ms)";
            GUILayout.Label(metricsLine, _labelStyle!);
            if (res.TopActions.Count > 0)
            {
                GUILayout.Space(4);
                GUILayout.Label(IsZh ? "推荐操作:" : "Top Recommendations:", _mutedStyle!);
                int rank = 1;
                foreach (var act in res.TopActions.Take(6))
                {
                    GUILayout.Label(
                        $"#{rank++} [{act.Prob * 100,5:F1}%] {act.Label}  ({act.DeltaWin * 100:+0.0;-0.0}%)",
                        _labelStyle!
                    );
                }
            }
            if (res.PlacementChanged && res.RecommendedPlacement.Count > 0)
            {
                GUILayout.Space(4);
                GUILayout.Label(IsZh ? "推荐摆盘 (左->右):" : "Recommended Placement:", _mutedStyle!);
                var moved = res.RecommendedPlacement.Where(p => p.Changed).Take(4);
                foreach (var p in moved)
                {
                    var fromTxt = p.FromSection == "Stash"
                        ? (IsZh ? "背包" : "Stash")
                        : (IsZh ? $"槽{p.FromSocket}" : $"S{p.FromSocket}");
                    GUILayout.Label(
                        $"  {p.Name}: {fromTxt} -> {(IsZh ? $"槽{p.ToSocket}" : $"S{p.ToSocket}")}",
                        _labelStyle!
                    );
                }
            }
        }

        if (_showSettings)
        {
            GUILayout.Space(6);
            GUILayout.Label(IsZh ? "--- 设置与模型 ---" : "--- Settings & Models ---", _mutedStyle!);

            GUILayout.BeginHorizontal();
            GUILayout.Label(IsZh ? "界面语言:" : "Language:", _mutedStyle!, GUILayout.Width(72f));
            if (GUILayout.Button(IsZh ? "* 中文" : "  中文", _buttonStyle!))
            {
                if (_config.Language != "zh-CN")
                {
                    _config.Language = "zh-CN";
                    _config.Save();
                    _windowRect.height = 0f;
                    if (_lastFrame != null)
                        _client.EnqueueFrame(_lastFrame);
                }
            }
            if (GUILayout.Button(!IsZh ? "* English" : "  English", _buttonStyle!))
            {
                if (_config.Language != "en")
                {
                    _config.Language = "en";
                    _config.Save();
                    _windowRect.height = 0f;
                    if (_lastFrame != null)
                        _client.EnqueueFrame(_lastFrame);
                }
            }
            GUILayout.EndHorizontal();

            bool rec = GUILayout.Toggle(
                _config.RecordTrajectories,
                IsZh ? "录制对局轨迹 (JSONL)" : "Record Trajectories (JSONL)",
                _toggleStyle!
            );
            if (rec != _config.RecordTrajectories)
            {
                _config.RecordTrajectories = rec;
                _config.Save();
            }

            bool autoSrv = GUILayout.Toggle(
                _config.AutoStartServer,
                IsZh ? "自动启动本地推理服务" : "Auto-start Local Server",
                _toggleStyle!
            );
            if (autoSrv != _config.AutoStartServer)
            {
                _config.AutoStartServer = autoSrv;
                _config.Save();
            }

            bool hl = GUILayout.Toggle(
                _config.HighlightBestAction,
                IsZh ? "高亮最佳推荐操作区域" : "Highlight Best Action Area",
                _toggleStyle!
            );
            if (hl != _config.HighlightBestAction)
            {
                _config.HighlightBestAction = hl;
                if (!hl)
                    _highlighter.Invalidate();
                _config.Save();
            }

            if (GUILayout.Button(IsZh ? "打开模型目录" : "Open Models Folder", _buttonStyle!))
            {
                try
                {
                    Process.Start("explorer.exe", $"\"{AdvisorConfig.ModelsDir}\"");
                }
                catch { }
            }

            GUILayout.Label(IsZh ? "选择模型:" : "Select Model:", _mutedStyle!);
            foreach (var m in res.AvailableModels)
            {
                var mark = m == _config.SelectedModel ? "* " : "  ";
                if (GUILayout.Button($"{mark}{LocalizeModelName(m)}", _buttonStyle!))
                {
                    _config.SelectedModel = m;
                    _config.Save();
                    _client.RequestModelSelect(m);
                    if (_lastFrame != null)
                        _client.EnqueueFrame(_lastFrame);
                }
            }
        }

        GUILayout.EndVertical();
        GUI.DragWindow(new Rect(0, 0, 10000, 24));
    }

    private void OnDestroy()
    {
        _highlighter.Dispose();
        if (_bgTex != null)
            Destroy(_bgTex);
        if (_cjkFont != null)
            Destroy(_cjkFont);
    }
}

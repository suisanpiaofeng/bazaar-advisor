using BazaarAdvisor.Net;
using BazaarAdvisor.Observation;
using TheBazaar;
using UnityEngine;

namespace BazaarAdvisor.UI;

/// <summary>
/// Resolves the highest-probability recommended action to its in-game 3D/UI clickable bounds
/// and draws a click-through IMGUI highlight border + badge over it.
/// </summary>
public sealed class ActionHighlighter : IDisposable
{
    private Texture2D? _solidTex;
    private Texture2D? _badgeBgTex;
    private GUIStyle? _badgeStyle;

    private float _nextResolveTime;
    private string _cachedKey = "";
    private Rect? _cachedRect;
    private string _cachedBadge = "";
    private readonly List<(Rect Rect, string Badge)> _cachedPlacements = new();

    public void Invalidate()
    {
        _cachedKey = "";
        _cachedRect = null;
        _cachedPlacements.Clear();
        _nextResolveTime = 0f;
    }

    public void UpdateAndDraw(ObsFrame? frame, AdvisorResult res, bool enabled, bool isZh, Font? cjkFont)
    {
        if (!enabled || frame == null || !res.Connected || res.TopActions.Count == 0)
            return;
        if (res.FrameSeq != frame.FrameSeq)
        {
            Invalidate();
            return;
        }

        var best = res.TopActions[0];
        var legal = frame.LegalActions.FirstOrDefault(a => a.Id == best.ActionId && a.Cmd == best.Cmd);
        if (legal == null)
        {
            Invalidate();
            return;
        }

        var placeKey = res.PlacementChanged && res.RecommendedPlacement.Count > 0
            ? string.Join(",", res.RecommendedPlacement.Where(p => p.Changed).Select(p => $"{p.InstanceId}:{p.ToSocket}"))
            : "";
        var key = $"{legal.Cmd}|{legal.TargetInstanceId}|{legal.Slot}|{best.Prob:F3}|{isZh}|{placeKey}";
        if (key != _cachedKey || Time.unscaledTime >= _nextResolveTime)
        {
            _cachedKey = key;
            _nextResolveTime = Time.unscaledTime + 0.25f;
            var cardLookup = BuildCardLookup();
            _cachedRect = ResolveScreenRect(legal, cardLookup);
            _cachedBadge = isZh
                ? $"★ 推荐 {best.Prob * 100:F0}%"
                : $"★ BEST {best.Prob * 100:F0}%";
            _cachedPlacements.Clear();
            if (res.PlacementChanged && res.RecommendedPlacement.Count > 0)
            {
                var cam = Camera.main;
                if (cam != null)
                {
                    foreach (var p in res.RecommendedPlacement)
                    {
                        if (!p.Changed || string.IsNullOrEmpty(p.InstanceId)) continue;
                        if (!cardLookup.TryGetValue(p.InstanceId, out var go)) continue;
                        var pr = ComputeScreenBounds(cam, go);
                        if (pr is Rect pRect)
                        {
                            var badge = isZh ? $"→ 槽位{p.ToSocket}" : $"→ Slot {p.ToSocket}";
                            _cachedPlacements.Add((pRect, badge));
                        }
                    }
                }
            }
        }

        if (_cachedRect is Rect r)
            DrawHighlightBox(r, _cachedBadge, cjkFont);

        foreach (var (pRect, badge) in _cachedPlacements)
            DrawHighlightBox(pRect, badge, cjkFont);
    }

    private static Rect? ResolveScreenRect(LegalActionSnapshot legal, Dictionary<string, GameObject> cardLookup)
    {
        try
        {
            var cam = Camera.main;
            if (cam == null)
                return null;

            GameObject? targetGo = null;
            if (!string.IsNullOrEmpty(legal.TargetInstanceId))
            {
                targetGo = FindCardGameObject(legal.TargetInstanceId!, cardLookup);
            }
            else if (legal.Cmd == "Reroll")
            {
                var btn = UnityEngine.Object.FindAnyObjectByType<RerollButton>();
                if (btn != null && btn.isActiveAndEnabled && btn.IsInteractable)
                    targetGo = btn.gameObject;
            }
            else if (legal.Cmd == "ExitCurrentState")
            {
                var btn = UnityEngine.Object.FindAnyObjectByType<ExitButton>();
                if (btn != null && btn.isActiveAndEnabled && btn.IsInteractable)
                    targetGo = btn.gameObject;
            }

            if (targetGo == null || !targetGo.activeInHierarchy)
                return null;

            return ComputeScreenBounds(cam, targetGo);
        }
        catch
        {
            return null;
        }
    }

    private static Dictionary<string, GameObject> BuildCardLookup()
    {
        var map = new Dictionary<string, GameObject>(StringComparer.Ordinal);
        var cards = UnityEngine.Object.FindObjectsByType<CardController>(FindObjectsSortMode.None);
        foreach (var cc in cards)
        {
            if (cc == null || !cc.gameObject.activeInHierarchy)
                continue;
            if (!cc.IsCardVisible && cc is not EncounterController)
                continue;
            var data = cc.CardData;
            if (data != null && !string.IsNullOrEmpty(data.InstanceId.Value))
                map[data.InstanceId.Value] = cc.gameObject;
        }
        return map;
    }

    private static GameObject? FindCardGameObject(string instanceId, Dictionary<string, GameObject> cardLookup)
    {
        if (cardLookup.TryGetValue(instanceId, out var go))
            return go;
        if (instanceId.StartsWith("pvp_", StringComparison.OrdinalIgnoreCase))
        {
            var encounters = UnityEngine.Object.FindObjectsByType<EncounterController>(FindObjectsSortMode.None);
            foreach (var ec in encounters)
            {
                if (ec == null || !ec.gameObject.activeInHierarchy)
                    continue;
                if (ec.IsSelectableEncounter || ec.IsHeroPortrait || ec.gameObject.name.IndexOf("pvp", StringComparison.OrdinalIgnoreCase) >= 0)
                    return ec.gameObject;
            }
        }
        return null;
    }

    private static Rect? ComputeScreenBounds(Camera cam, GameObject go)
    {
        var rt = go.GetComponent<RectTransform>();
        if (rt != null)
        {
            var corners = new Vector3[4];
            rt.GetWorldCorners(corners);
            var canvas = go.GetComponentInParent<Canvas>();
            Camera? uiCam = (canvas != null && canvas.renderMode == RenderMode.ScreenSpaceOverlay) ? null : (canvas?.worldCamera ?? cam);
            float minX = float.MaxValue, minY = float.MaxValue, maxX = float.MinValue, maxY = float.MinValue;
            for (int i = 0; i < 4; i++)
            {
                var spUi = RectTransformUtility.WorldToScreenPoint(uiCam, corners[i]);
                float gx = spUi.x;
                float gy = Screen.height - spUi.y;
                if (gx < minX) minX = gx;
                if (gx > maxX) maxX = gx;
                if (gy < minY) minY = gy;
                if (gy > maxY) maxY = gy;
            }
            if (maxX > minX && maxY > minY)
                return new Rect(minX, minY, maxX - minX, maxY - minY);
        }
        var box = go.GetComponent<BoxCollider>() ?? go.GetComponentInChildren<BoxCollider>();
        if (box != null && box.enabled)
        {
            var c = box.center;
            var e = box.size * 0.5f;
            Span<Vector3> pts = stackalloc Vector3[8];
            int k = 0;
            for (int sx = -1; sx <= 1; sx += 2)
                for (int sy = -1; sy <= 1; sy += 2)
                    for (int sz = -1; sz <= 1; sz += 2)
                        pts[k++] = box.transform.TransformPoint(c + new Vector3(e.x * sx, e.y * sy, e.z * sz));
            return ProjectPointsToGuiRect(cam, pts);
        }

        var colliders = go.GetComponentsInChildren<Collider>(false);
        Bounds? combined = null;
        foreach (var col in colliders)
        {
            if (!col.enabled)
                continue;
            combined = combined is Bounds b ? Encapsulate(b, col.bounds) : col.bounds;
        }

        if (combined == null)
        {
            var renderers = go.GetComponentsInChildren<Renderer>(false);
            foreach (var ren in renderers)
            {
                if (!ren.enabled)
                    continue;
                combined = combined is Bounds b ? Encapsulate(b, ren.bounds) : ren.bounds;
            }
        }

        if (combined is Bounds wb)
        {
            var c = wb.center;
            var e = wb.extents;
            Span<Vector3> pts = stackalloc Vector3[8];
            int k = 0;
            for (int sx = -1; sx <= 1; sx += 2)
                for (int sy = -1; sy <= 1; sy += 2)
                    for (int sz = -1; sz <= 1; sz += 2)
                        pts[k++] = c + new Vector3(e.x * sx, e.y * sy, e.z * sz);
            return ProjectPointsToGuiRect(cam, pts);
        }

        var sp = cam.WorldToScreenPoint(go.transform.position);
        if (sp.z <= 0f)
            return null;
        return new Rect(sp.x - 45f, Screen.height - sp.y - 45f, 90f, 90f);
    }

    private static Bounds Encapsulate(Bounds a, Bounds b)
    {
        a.Encapsulate(b);
        return a;
    }

    private static Rect? ProjectPointsToGuiRect(Camera cam, ReadOnlySpan<Vector3> worldPts)
    {
        float minX = float.MaxValue;
        float minY = float.MaxValue;
        float maxX = float.MinValue;
        float maxY = float.MinValue;
        bool anyVisible = false;

        for (int i = 0; i < worldPts.Length; i++)
        {
            var sp = cam.WorldToScreenPoint(worldPts[i]);
            if (sp.z <= 0f)
                continue;
            anyVisible = true;
            float gx = sp.x;
            float gy = Screen.height - sp.y;
            if (gx < minX) minX = gx;
            if (gx > maxX) maxX = gx;
            if (gy < minY) minY = gy;
            if (gy > maxY) maxY = gy;
        }

        if (!anyVisible)
            return null;

        const float pad = 6f;
        var rect = Rect.MinMaxRect(minX - pad, minY - pad, maxX + pad, maxY + pad);
        if (rect.width < 18f || rect.height < 18f)
            return null;
        if (rect.xMax < 0f || rect.yMax < 0f || rect.xMin > Screen.width || rect.yMin > Screen.height)
            return null;
        return rect;
    }

    private void EnsureTextures(Font? font)
    {
        if (_solidTex == null)
        {
            _solidTex = new Texture2D(1, 1, TextureFormat.RGBA32, false)
            {
                hideFlags = HideFlags.HideAndDontSave,
            };
            _solidTex.SetPixel(0, 0, Color.white);
            _solidTex.Apply();
        }
        if (_badgeBgTex == null)
        {
            _badgeBgTex = new Texture2D(1, 1, TextureFormat.RGBA32, false)
            {
                hideFlags = HideFlags.HideAndDontSave,
            };
            _badgeBgTex.SetPixel(0, 0, new Color(0.10f, 0.08f, 0.02f, 0.92f));
            _badgeBgTex.Apply();
        }
        if (_badgeStyle == null)
        {
            _badgeStyle = new GUIStyle(GUI.skin.label)
            {
                fontSize = 13,
                fontStyle = FontStyle.Bold,
                alignment = TextAnchor.MiddleCenter,
                wordWrap = false,
                clipping = TextClipping.Overflow,
                padding = new RectOffset(8, 8, 3, 3),
                font = font,
            };
            _badgeStyle.normal.textColor = new Color(1.0f, 0.88f, 0.25f);
            _badgeStyle.normal.background = _badgeBgTex;
        }
    }

    private void DrawHighlightBox(Rect rect, string badgeText, Font? cjkFont)
    {
        EnsureTextures(cjkFont ?? GUI.skin.label.font);
        float pulse = 0.68f + 0.32f * Mathf.Sin(Time.unscaledTime * 5.0f);
        var borderColor = new Color(1.0f, 0.82f, 0.18f, pulse);
        var fillColor = new Color(1.0f, 0.85f, 0.25f, 0.08f * pulse);
        const float t = 3.5f;

        var prevColor = GUI.color;
        GUI.color = fillColor;
        GUI.DrawTexture(rect, _solidTex!);

        GUI.color = borderColor;
        GUI.DrawTexture(new Rect(rect.x, rect.y, rect.width, t), _solidTex!);
        GUI.DrawTexture(new Rect(rect.x, rect.yMax - t, rect.width, t), _solidTex!);
        GUI.DrawTexture(new Rect(rect.x, rect.y, t, rect.height), _solidTex!);
        GUI.DrawTexture(new Rect(rect.xMax - t, rect.y, t, rect.height), _solidTex!);

        GUI.color = Color.white;
        var badgeSize = _badgeStyle!.CalcSize(new GUIContent(badgeText));
        float bw = badgeSize.x + 8f;
        float bh = badgeSize.y + 4f;
        float bx = Mathf.Clamp(rect.x, 4f, Mathf.Max(4f, Screen.width - bw - 4f));
        float by = rect.y - bh - 3f;
        if (by < 4f)
            by = rect.y + 4f;
        GUI.Label(new Rect(bx, by, bw, bh), badgeText, _badgeStyle);
        GUI.color = prevColor;
    }

    public void Dispose()
    {
        if (_solidTex != null)
            UnityEngine.Object.Destroy(_solidTex);
        if (_badgeBgTex != null)
            UnityEngine.Object.Destroy(_badgeBgTex);
    }
}

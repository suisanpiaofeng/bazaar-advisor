using System.Collections;
using System.Reflection;
using BazaarAdvisor.Observation;
using BazaarAdvisor.Recording;
using BazaarGameClient.Domain.Models.Cards;
using BazaarGameShared.Domain.Core;
using HarmonyLib;
using Networking;

namespace BazaarAdvisor.Patches;

[HarmonyPatch]
internal static class CommandRecordPatch
{
    private static readonly string[] CmdMethods =
    {
        "SelectItem",
        "SendMoveItem",
        "SendSelectSkill",
        "SelectEncounter",
        "SendReRollSelection",
        "SendExitCurrentState",
        "SendSellCard",
        "SendCommitToPedestal",
        "SendAbandonRun",
    };

    private static IEnumerable<MethodBase> TargetMethods()
    {
        var list = new List<MethodBase>();
        var initRun = AccessTools.Method(typeof(HttpGameClient), "SendInitializeRun");
        if (initRun != null)
            list.Add(initRun);

        var cmdType = AccessTools.TypeByName("TheBazaar.Cmd");
        if (cmdType != null)
        {
            var methodSet = new HashSet<string>(CmdMethods, StringComparer.Ordinal);
            foreach (var m in AccessTools.GetDeclaredMethods(cmdType))
            {
                if (methodSet.Contains(m.Name))
                    list.Add(m);
            }
        }
        return list;
    }

    [HarmonyPrefix]
    private static void Prefix(MethodBase __originalMethod, object[] __args)
    {
        try
        {
            var recorder = TrajectoryRecorder.Instance;
            if (recorder == null)
                return;

            var parameters = __originalMethod.GetParameters();
            var args = new Dictionary<string, object?>();
            for (int i = 0; i < parameters.Length && i < __args.Length; i++)
            {
                if (__args[i] is Delegate) continue;
                args[parameters[i].Name ?? $"arg{i}"] = Describe(__args[i]);
            }

            string cmdName = __originalMethod.Name switch
            {
                "SelectItem" => "SendSelectItem",
                "SelectEncounter" => "SendSelectEncounter",
                var n => n,
            };

            var preState = StateCollector.TryCapture();
            recorder.RecordCommand(cmdName, args, preState);
        }
        catch (Exception ex)
        {
            UnityEngine.Debug.LogWarning($"[BazaarAdvisor] CommandRecordPatch error: {ex.Message}");
        }
    }

    private static object? Describe(object? value) =>
        value switch
        {
            null => null,
            string s => s,
            InstanceId id => id.Value,
            Card c => c.InstanceId.Value,
            Enum e => e.ToString(),
            IEnumerable list => list.Cast<object?>().Select(Describe).ToList(),
            _ when value.GetType().IsPrimitive => value,
            _ => value.ToString(),
        };
}

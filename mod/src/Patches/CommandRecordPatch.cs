using System.Collections;
using System.Reflection;
using BazaarAdvisor.Observation;
using BazaarAdvisor.Recording;
using BazaarGameShared.Domain.Core;
using HarmonyLib;
using Networking;

namespace BazaarAdvisor.Patches;

[HarmonyPatch]
internal static class CommandRecordPatch
{
    private static readonly string[] Methods =
    {
        "SendInitializeRun",
        "SendSelectItem",
        "SendMoveItem",
        "SendSelectSkill",
        "SendSelectEncounter",
        "SendReRollSelection",
        "SendExitCurrentState",
        "SendSellCard",
        "SendCommitToPedestal",
        "SendAbandonRun",
    };

    private static IEnumerable<MethodBase> TargetMethods() =>
        Methods
            .Select(name => AccessTools.Method(typeof(HttpGameClient), name))
            .Where(m => m != null)!;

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
                args[parameters[i].Name ?? $"arg{i}"] = Describe(__args[i]);
            }

            var preState = StateCollector.TryCapture();
            recorder.RecordCommand(__originalMethod.Name, args, preState);
        }
        catch
        {
            // Fault isolation: never interfere with live game commands
        }
    }

    private static object? Describe(object? value) =>
        value switch
        {
            null => null,
            string s => s,
            InstanceId id => id.Value,
            Enum e => e.ToString(),
            IEnumerable list => list.Cast<object?>().Select(Describe).ToList(),
            _ when value.GetType().IsPrimitive => value,
            _ => value.ToString(),
        };
}

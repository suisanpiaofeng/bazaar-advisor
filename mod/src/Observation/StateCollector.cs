using System.Collections;
using BazaarGameClient.Domain.Cards;
using BazaarGameClient.Domain.Models;
using BazaarGameClient.Domain.Models.Cards;
using BazaarGameShared.Domain.Cards;
using BazaarGameShared.Domain.Cards.Encounter.Combat;
using BazaarGameShared.Domain.Cards.Encounter.Pedestal;
using BazaarGameShared.Domain.Cards.Encounter.Pedestal.Behaviors;
using BazaarGameShared.Domain.Prerequisites.Conditionals;
using BazaarGameShared.Domain.Core;
using BazaarGameShared.Domain.Core.Types;
using BazaarGameShared.Domain.Players;
using TheBazaar;
using UnityEngine;

namespace BazaarAdvisor.Observation;

public sealed class ObsFrame
{
    public long FrameSeq { get; set; }
    public string Hero { get; set; } = "";
    public int Day { get; set; }
    public int Hour { get; set; }
    public int Gold { get; set; }
    public int Income { get; set; }
    public int Level { get; set; }
    public int Xp { get; set; }
    public int HealthMax { get; set; }
    public int Prestige { get; set; }
    public int Victories { get; set; }
    public int Losses { get; set; }
    public bool FatesUsed { get; set; }
    public int UnlockedSockets { get; set; }
    public int BoardLeftSocket { get; set; }
    public string Phase { get; set; } = "";
    public bool SelectionIsFree { get; set; }
    public bool CanExit { get; set; }
    public bool CanReroll { get; set; }
    public int RerollCost { get; set; }
    public PvpOpponentPublicSnapshot? PvpOpponentPublic { get; set; }
    public List<PveMonsterSnapshot>? PveMonsters { get; set; }
    public List<CardSnapshot> Board { get; set; } = new();
    public List<CardSnapshot> Stash { get; set; } = new();
    public List<CardSnapshot> Skills { get; set; } = new();
    public List<OfferingSnapshot> Offerings { get; set; } = new();
    public List<LegalActionSnapshot> LegalActions { get; set; } = new();

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["hero"] = Hero,
            ["day"] = Day,
            ["hour"] = Hour,
            ["gold"] = Gold,
            ["income"] = Income,
            ["level"] = Level,
            ["xp"] = Xp,
            ["health_max"] = HealthMax,
            ["max_hp"] = HealthMax,
            ["prestige"] = Prestige,
            ["victories"] = Victories,
            ["losses"] = Losses,
            ["fates_used"] = FatesUsed,
            ["unlocked_sockets"] = UnlockedSockets,
            ["board_left_socket"] = BoardLeftSocket,
            ["phase"] = Phase,
            ["selection_is_free"] = SelectionIsFree,
            ["can_exit"] = CanExit,
            ["can_reroll"] = CanReroll,
            ["reroll_cost"] = RerollCost,
            ["pvp_opponent_public"] = PvpOpponentPublic?.ToWireDict(),
            ["pve_monsters"] = PveMonsters?.Select(m => m.ToWireDict()).ToList(),
            ["board"] = Board.Select(c => c.ToWireDict()).ToList(),
            ["stash"] = Stash.Select(c => c.ToWireDict()).ToList(),
            ["skills"] = Skills.Select(c => c.ToWireDict()).ToList(),
            ["offerings"] = Offerings.Select(o => o.ToWireDict()).ToList(),
            ["legal_actions"] = LegalActions.Select(a => a.ToWireDict()).ToList(),
        };

    public string ComputeSignature()
    {
        var pvpSig = PvpOpponentPublic != null
            ? $"{PvpOpponentPublic.Hero}:{PvpOpponentPublic.Level}:{PvpOpponentPublic.Victories}"
            : "";
        var pveSig = PveMonsters != null
            ? string.Join(",", PveMonsters.Select(m => $"{m.TemplateId}:{m.MaxHp}:{m.Hand.Count}"))
            : "";
        return $"{Hero}|{Day}|{Hour}|{Gold}|{Income}|{Level}|{Xp}|{HealthMax}|{Prestige}|{Victories}|{Losses}|{Phase}|{SelectionIsFree}|{CanExit}|{CanReroll}|{RerollCost}|"
            + $"B:{string.Join(",", Board.Select(x => $"{x.InstanceId}:{x.Socket}:{x.Tier}:{x.Enchant}"))}"
            + $"|S:{string.Join(",", Stash.Select(x => $"{x.InstanceId}:{x.Socket}:{x.Tier}:{x.Enchant}"))}"
            + $"|K:{string.Join(",", Skills.Select(x => $"{x.InstanceId}:{x.Tier}"))}"
            + $"|O:{string.Join(",", Offerings.Select(x => $"{x.InstanceId}:{x.Price}:{x.Tier}:{x.Enchant}"))}"
            + $"|PVP:{pvpSig}|PVE:{pveSig}"
            + $"|L:{string.Join(",", LegalActions.Select(x => $"{x.Cmd}:{x.TargetInstanceId ?? x.Slot?.ToString() ?? ""}"))}";
    }
}

public sealed class CardSnapshot
{
    public string InstanceId { get; set; } = "";
    public string TemplateId { get; set; } = "";
    public string Tier { get; set; } = "";
    public string Size { get; set; } = "";
    public string Enchant { get; set; } = "";
    public int? Socket { get; set; }
    public List<string> Tags { get; set; } = new();
    public Dictionary<string, int> Attrs { get; set; } = new();

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["instance_id"] = InstanceId,
            ["template_id"] = TemplateId,
            ["tier"] = Tier,
            ["size"] = Size,
            ["enchant"] = Enchant,
            ["socket"] = Socket,
            ["tags"] = Tags,
            ["attrs"] = Attrs,
        };
}

public sealed class OfferingSnapshot
{
    public int Slot { get; set; }
    public string InstanceId { get; set; } = "";
    public string TemplateId { get; set; } = "";
    public string Kind { get; set; } = "";
    public string Tier { get; set; } = "";
    public string Size { get; set; } = "";
    public string Enchant { get; set; } = "";
    public int Price { get; set; }
    public List<string> Tags { get; set; } = new();
    public Dictionary<string, int> Attrs { get; set; } = new();

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["slot"] = Slot,
            ["instance_id"] = InstanceId,
            ["template_id"] = TemplateId,
            ["kind"] = Kind,
            ["tier"] = Tier,
            ["size"] = Size,
            ["enchant"] = Enchant,
            ["price"] = Price,
            ["tags"] = Tags,
            ["attrs"] = Attrs,
        };
}

public sealed class PvpOpponentPublicSnapshot
{
    public string Hero { get; set; } = "";
    public int Level { get; set; }
    public int Victories { get; set; }

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["hero"] = Hero,
            ["level"] = Level,
            ["victories"] = Victories,
        };
}

public sealed class PveMonsterSnapshot
{
    public int Index { get; set; }
    public string TemplateId { get; set; } = "";
    public string Name { get; set; } = "";
    public string Tier { get; set; } = "";
    public int Level { get; set; }
    public int MaxHp { get; set; }
    public int RewardGold { get; set; }
    public int RewardXp { get; set; }
    public List<Dictionary<string, object?>> Hand { get; set; } = new();
    public List<Dictionary<string, object?>> Skills { get; set; } = new();

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["index"] = Index,
            ["template_id"] = TemplateId,
            ["name"] = Name,
            ["tier"] = Tier,
            ["level"] = Level,
            ["max_hp"] = MaxHp,
            ["reward_gold"] = RewardGold,
            ["reward_xp"] = RewardXp,
            ["hand"] = Hand,
            ["skills"] = Skills,
        };
}

public sealed class LegalActionSnapshot
{
    public int Id { get; set; }
    public string Cmd { get; set; } = "";
    public int? Slot { get; set; }
    public string? TargetInstanceId { get; set; }
    public string? TargetTemplateId { get; set; }
    public string Label { get; set; } = "";

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["id"] = Id,
            ["cmd"] = Cmd,
            ["slot"] = Slot,
            ["target_instance_id"] = TargetInstanceId,
            ["target_template_id"] = TargetTemplateId,
            ["label"] = Label,
        };
}

public static class StateCollector
{
    private static long _nextFrameSeq;
    private static float _nextErrorLogTime;

    public static ObsFrame? TryCapture()
    {
        try
        {
            var run = Data.Run;
            var player = run?.Player;
            if (run == null || player == null)
                return null;

            var runState = Data.CurrentState as RunState;
            var rules = runState?.SelectionContextRules;
            int day = (int)run.Day;
            // T1 clock split (bazaarnet NONCOMBAT_1TO1 §2): the official Hour counter is 1-based and
            // advances when a TOP-LEVEL encounter is SELECTED (RunHourChanged / SimUpdateRun.Hour).
            // The old "+1 display shift" double-counted that advance: recordings show EncounterSelect
            // at raw hour H and the entered shop at H+1, exactly like RunEngine (select h1 -> shop h2,
            // PvE select h3, PvP prep h6). Report the raw counter verbatim.
            int hour = Math.Clamp((int)run.Hour, 1, 6);
            int level = player.GetAttributeValue(EPlayerAttributeType.Level) ?? 1;
            // Prefer the server-pushed unlock bitmask (PlayerSnapshotDTO.UnlockedSlots ->
            // Hand.Container.UnlockedSockets); the level formula is only a fallback, mirroring
            // RunEngine._injectedUnlockedSockets.
            int unlocked = CountUnlockedBoardSockets(player.Hand) is int liveUnlocked and > 0
                ? liveUnlocked
                : Math.Min(10, 4 + 2 * Math.Max(0, level - 1));
            var board = ReadContainer(player.Hand);
            var stash = ReadContainer(player.Stash);
            var skills = ReadSkills(player);
            var ownedIds = new HashSet<string>(StringComparer.Ordinal);
            foreach (var c in board) if (!string.IsNullOrEmpty(c.InstanceId)) ownedIds.Add(c.InstanceId);
            foreach (var c in stash) if (!string.IsNullOrEmpty(c.InstanceId)) ownedIds.Add(c.InstanceId);
            foreach (var c in skills) if (!string.IsNullOrEmpty(c.InstanceId)) ownedIds.Add(c.InstanceId);
            var offerings = ReadOfferings(runState, ownedIds);
            string phase = InferPhase(day, hour, board, skills, offerings, runState);

            var frame = new ObsFrame
            {
                FrameSeq = System.Threading.Interlocked.Increment(ref _nextFrameSeq),
                Hero = player.Hero.ToString(),
                Day = day,
                Hour = hour,
                Victories = unchecked((int)run.Victories),
                Losses = unchecked((int)run.Losses),
                Gold = player.GetAttributeValue(EPlayerAttributeType.Gold) ?? 0,
                Income = player.GetAttributeValue(EPlayerAttributeType.Income) ?? 0,
                Level = level,
                Xp = player.GetAttributeValue(EPlayerAttributeType.Experience) ?? 0,
                HealthMax = player.GetAttributeValue(EPlayerAttributeType.HealthMax) ?? 0,
                Prestige = player.GetAttributeValue(EPlayerAttributeType.Prestige) ?? 0,
                FatesUsed = run.HasVisitedFates,
                UnlockedSockets = unlocked,
                BoardLeftSocket = (10 - unlocked) / 2,
                Phase = phase,
                // T2 (RunEngine.EnterEventEncounter / OpenPendingDealtSelection): a rules-less event
                // screen defaults SelectionIsFree to TRUE (`rules?.SelectionIsFree ?? true`), while
                // the top-level select screens (no rules) report FALSE. Reading null as false
                // under-reported free picks on rules-less shops.
                SelectionIsFree = rules != null
                    ? rules.SelectionIsFree
                    : phase is not ("EncounterSelect" or "PvESelect" or "PvPPrep"),
                // R-EXIT-3 (docs/LEGAL_RULES_OFFICIAL §3.6 / D10): the official ExitButton gate is
                // `CanHandleOperation(StateOps.ExitState) && SelectionContextRules?.CanExit ?? true`.
                // A null rules object therefore means the button IS available; reading it as false
                // under-reported can_exit on every rules-less screen.
                CanExit = rules?.CanExit ?? true,
                CanReroll = false,
                RerollCost = rules?.RerollRules != null
                    ? unchecked((int)(runState?.RerollCost ?? 2u))
                    : -1,
                PvpOpponentPublic = phase == "PvPPrep" ? ReadPvpOpponent() : null,
                PveMonsters = phase == "PvESelect" ? ReadPveMonsters(runState) : null,
                Board = board,
                Stash = stash,
                Skills = skills,
                Offerings = offerings,
            };

            BuildLegalActions(frame, runState);
            return frame;
        }
        catch (Exception ex)
        {
            if (Time.unscaledTime >= _nextErrorLogTime)
            {
                _nextErrorLogTime = Time.unscaledTime + 10f;
                Debug.LogWarning($"[BazaarAdvisor] StateCollector.TryCapture error: {ex.Message}");
            }
            return null;
        }
    }

    /// <summary>Number of unlocked board sockets from the server-pushed bitmask (0 = unavailable).</summary>
    private static int CountUnlockedBoardSockets(object? inventory)
    {
        try
        {
            var container = (inventory as CardContainer)?.Container;
            if (container == null) return 0;
            ushort mask = container.UnlockedSockets;
            int n = 0;
            for (int i = 0; i < 10; i++)
                if ((mask & (1 << i)) != 0) n++;
            return n;
        }
        catch { return 0; }
    }

    private static List<CardSnapshot> ReadContainer(object? inventory)
    {
        var list = new List<CardSnapshot>();
        var container = (inventory as CardContainer)?.Container;
        if (container == null)
            return list;

        foreach (var (socketable, socketId) in container.GetCardsAndSockets())
        {
            if (socketable is ItemCard item)
                list.Add(FromItem(item, (int)socketId));
        }
        return list;
    }

    private static List<CardSnapshot> ReadSkills(object player)
    {
        var list = new List<CardSnapshot>();
        var skillsProp = player.GetType().GetProperty("Skills")?.GetValue(player);
        if (skillsProp is CardContainer cc && cc.Container != null)
        {
            foreach (var (socketable, _) in cc.Container.GetCardsAndSockets())
            {
                if (socketable is Card c)
                    list.Add(FromGenericCard(c, null));
            }
        }
        else if (skillsProp is IEnumerable enumerable)
        {
            foreach (var obj in enumerable)
            {
                if (obj is Card c)
                    list.Add(FromGenericCard(c, null));
            }
        }
        return list;
    }

    private static List<OfferingSnapshot> ReadOfferings(RunState? runState, HashSet<string>? ownedIds = null)
    {
        var list = new List<OfferingSnapshot>();
        if (runState?.SelectionSet == null)
            return list;

        int slot = 0;
        foreach (var entry in runState.SelectionSet)
        {
            var instanceId = InstanceId.TryParse(entry);
            if (!Data.Entities.TryGetValue(instanceId, out var card) || card == null)
            {
                slot++;
                continue;
            }
            if (ownedIds != null && !string.IsNullOrEmpty(card.InstanceId.Value) && ownedIds.Contains(card.InstanceId.Value))
            {
                slot++;
                continue;
            }

            string kind = card is ItemCard ? "Item" : card.GetType().Name;
            string tier = card.Tier.ToString();
            string size = card.Size.ToString();
            string enchant = card is ItemCard ic ? (ic.Enchantment?.ToString() ?? "") : "";
            var tags = card.Tags?.Select(t => t.ToString()).ToList() ?? new List<string>();
            var attrs = card.Attributes?.ToDictionary(p => p.Key.ToString(), p => p.Value)
                ?? new Dictionary<string, int>();

            int price = attrs.TryGetValue("BuyPrice", out var bp) ? bp : 0;

            list.Add(
                new OfferingSnapshot
                {
                    Slot = slot,
                    InstanceId = card.InstanceId.Value,
                    TemplateId = card.TemplateId.ToString(),
                    Kind = kind,
                    Tier = tier,
                    Size = size,
                    Enchant = enchant,
                    Price = price,
                    Tags = tags,
                    Attrs = attrs,
                }
            );
            slot++;
        }
        return list;
    }

    private static int ItemWidth(string? size) =>
        size switch
        {
            "Small" => 1,
            "Medium" => 2,
            "Large" => 3,
            _ => 1,
        };

    private static bool HasSpaceForItem(ObsFrame frame, OfferingSnapshot off)
    {
        // R-BUY-3: a duplicate template at the same tier fuses in place and skips the space check.
        // Official CanFuse requires Tier < Diamond (Legendary is above Diamond in ETier).
        if (!string.IsNullOrEmpty(off.TemplateId)
            && off.Tier != "Diamond"
            && off.Tier != "Legendary")
        {
            foreach (var c in frame.Board)
            {
                if (c.TemplateId == off.TemplateId && c.Tier == off.Tier)
                    return true;
            }
            foreach (var c in frame.Stash)
            {
                if (c.TemplateId == off.TemplateId && c.Tier == off.Tier)
                    return true;
            }
        }

        // R-BUY-4: official CardOperationUtility.GetAvailableContainer asks the container
        // `HasSpaceFor(card)` = `CountEmptySockets() >= Size`, i.e. the TOTAL number of empty
        // unlocked sockets — NOT a contiguous run. AddItemToContainer then clamps the target and
        // squeezes/repacks the linked list (R-BUY-5), so a fragmented board still accepts the card.
        // (The previous contiguous-run check was stricter than the official client and than the
        //  sim's current physics.)
        int w = ItemWidth(off.Size);
        int left = (10 - frame.UnlockedSockets) / 2;
        int right = left + frame.UnlockedSockets;
        return CountEmptySockets(frame.Board, left, right) >= w
            || CountEmptySockets(frame.Stash, 0, 10) >= w;
    }

    /// <summary>Empty (unoccupied) sockets inside the unlocked window, mirroring CountEmptySockets().</summary>
    private static int CountEmptySockets(List<CardSnapshot> cards, int lo, int hiExclusive)
    {
        var occ = new bool[10];
        foreach (var c in cards)
        {
            if (c.Socket is not int s) continue;
            int cw = ItemWidth(c.Size);
            for (int k = 0; k < cw && s + k < 10; k++)
                if (s + k >= 0) occ[s + k] = true;
        }
        int empty = 0;
        for (int s = lo; s < hiExclusive && s < 10; s++)
            if (s >= 0 && !occ[s]) empty++;
        return empty;
    }

    private static void BuildLegalActions(ObsFrame frame, RunState? runState)
    {
        int id = 0;
        // Top-level select screens send SelectEncounterCommand; event-step screens (StartRun /
        // ShopOrEvent / LevelUp / Fates) send the same client command but the sim encodes those
        // picks as SelectItem(index) — keep the collector's vocabulary aligned with the phase.
        bool choiceScreen = frame.Phase is "EncounterSelect" or "PvESelect" or "PvPPrep";
        foreach (var off in frame.Offerings)
        {
            string cmd = off.Kind switch
            {
                "Item" => "SelectItem",
                "SkillCard" => "SelectSkill",
                _ => choiceScreen ? "SelectEncounter" : "SelectItem",
            };
            // R-ENC-1: SelectEncounterCommand checks CanBuyCard only — no SelectionIsFree escape.
            // R-BUY-2 / R-SKILL-2: item/skill picks get the SelectionIsFree escape hatch.
            bool afford = cmd == "SelectEncounter"
                ? off.Price <= frame.Gold
                : frame.SelectionIsFree || off.Price <= frame.Gold;
            if (!afford)
                continue;
            if (cmd == "SelectItem" && off.Kind == "Item" && !HasSpaceForItem(frame, off))
                continue;

            string detail = string.IsNullOrWhiteSpace(off.Tier) ? off.Kind : $"{off.Tier} {off.Kind}";
            frame.LegalActions.Add(
                new LegalActionSnapshot
                {
                    Id = id++,
                    Cmd = cmd,
                    Slot = off.Slot,
                    TargetInstanceId = off.InstanceId,
                    TargetTemplateId = off.TemplateId,
                    Label = $"{cmd}[{off.Slot}] {detail}",
                }
            );
        }

        if (frame.Phase == "Pedestal")
        {
            // P1-13: only offer cards that are actually eligible for this pedestal
            // (mirrors RunEngine.IsEligibleForPedestal: upgrade tier cap, enchant eligibility, SelectionCriteria).
            var ped = GetActivePedestalTemplate(runState);
            foreach (var item in frame.Board)
            {
                if (!IsEligibleForPedestal(item, ped)) continue;
                frame.LegalActions.Add(
                    new LegalActionSnapshot
                    {
                        Id = id++,
                        Cmd = "CommitToPedestal",
                        TargetInstanceId = item.InstanceId,
                        TargetTemplateId = item.TemplateId,
                        Label = $"Commit Board[{item.Socket}] ({item.Tier})",
                    }
                );
            }
            foreach (var item in frame.Stash)
            {
                if (!IsEligibleForPedestal(item, ped)) continue;
                frame.LegalActions.Add(
                    new LegalActionSnapshot
                    {
                        Id = id++,
                        Cmd = "CommitToPedestal",
                        TargetInstanceId = item.InstanceId,
                        TargetTemplateId = item.TemplateId,
                        Label = $"Commit Stash[{item.Socket}] ({item.Tier})",
                    }
                );
            }
        }

        if (runState != null)
        {
            var rules = runState.SelectionContextRules;
            // R-RR-3/6: the official button reads `_rerollsRemaining = RerollsRemaining ?? uint.MaxValue`
            // (null = UNLIMITED, e.g. Pearl's Dig Site) and `_rerollCost = RerollCost ?? -1`
            // (null = unavailable). The old `?? 0` reading disabled every unlimited-reroll shop.
            bool canRerollRule =
                rules?.RerollRules != null
                && (runState.RerollsRemaining ?? uint.MaxValue) != 0
                && runState.RerollCost.HasValue
                && frame.Gold >= unchecked((int)runState.RerollCost.Value);
            bool canRerollNow = canRerollRule && IsRerollButtonReady();
            frame.CanReroll = canRerollNow;
            if (canRerollNow)
            {
                frame.LegalActions.Add(
                    new LegalActionSnapshot
                    {
                        Id = id++,
                        Cmd = "Reroll",
                        Label = "Reroll",
                    }
                );
            }

            if (frame.CanExit && IsExitButtonReady())
            {
                frame.LegalActions.Add(
                    new LegalActionSnapshot
                    {
                        Id = id++,
                        Cmd = "ExitCurrentState",
                        Label = "Exit / Continue",
                    }
                );
            }
        }

        // D1: the official ChoiceState (StartRun / select screens) allows SellItem too — only
        // Combat and Done forbid it. The old StartRun exclusion was stricter than both the
        // official AllowedOps matrix and RunEngine's fixed enumeration.
        bool inCombat = frame.Phase == "Combat" || Data.IsInCombat;
        if (!inCombat && frame.Phase != "Done")
        {
            foreach (var item in frame.Board)
            {
                if (!IsCardSellable(item)) continue;
                frame.LegalActions.Add(
                    new LegalActionSnapshot
                    {
                        Id = id++,
                        Cmd = "SellCard",
                        TargetInstanceId = item.InstanceId,
                        TargetTemplateId = item.TemplateId,
                        Label = $"Sell Board[{item.Socket}] ({item.Tier})",
                    }
                );
            }
            foreach (var item in frame.Stash)
            {
                if (!IsCardSellable(item)) continue;
                frame.LegalActions.Add(
                    new LegalActionSnapshot
                    {
                        Id = id++,
                        Cmd = "SellCard",
                        TargetInstanceId = item.InstanceId,
                        TargetTemplateId = item.TemplateId,
                        Label = $"Sell Stash[{item.Socket}] ({item.Tier})",
                    }
                );
            }
        }
    }

    private static TCardEncounterPedestal? GetActivePedestalTemplate(RunState? runState)
    {
        try
        {
            if (runState == null || string.IsNullOrEmpty(runState.CurrentEncounterId)) return null;
            var encId = InstanceId.TryParse(runState.CurrentEncounterId);
            if (!Data.Entities.TryGetValue(encId, out var encCard) || encCard == null) return null;
            return encCard.GetTemplate() as TCardEncounterPedestal;
        }
        catch { return null; }
    }

    private static bool IsEligibleForPedestal(CardSnapshot snap, TCardEncounterPedestal? ped)
    {
        if (ped == null) return true; // no template info available -> do not over-filter
        try
        {
            // R-PED-3 (RunEngine.CheckPedestalEligibility): null SelectionCriteria accepts NO card.
            if (ped.SelectionCriteria == null) return false;
            var iid = InstanceId.TryParse(snap.InstanceId);
            if (!Data.Entities.TryGetValue(iid, out var liveCard) || liveCard == null) return true;
            var ctx = new CardConditionalContext(Data.Run, new List<ICard> { liveCard }, liveCard, null);
            if (!ped.SelectionCriteria.IsSatisfiedBy(liveCard, ctx)) return false;
            if (ped.Behavior is TPedestalBehaviorEnchant ench)
            {
                if (liveCard is not ItemCard ic) return false;
                var enchantments = ic.GetEnchantments();
                if (enchantments == null || !enchantments.ContainsKey(ench.Enchantment)) return false;
            }
            // D8 SIM-GUARD tier cap (kept for parity with RunEngine; no DB pedestal decides on it).
            if (ped.Behavior is TPedestalBehaviorUpgrade && (snap.Tier == "Diamond" || snap.Tier == "Legendary"))
                return false;
            return true;
        }
        catch { return false; }
    }

    private static bool IsCardSellable(CardSnapshot card)
    {
        if (card.Tags.Contains("Unsellable"))
            return false;
        if (card.Attrs.TryGetValue("SellPrice", out var sp) && sp < 0)
            return false;
        return true;
    }

    private static string InferPhase(
        int day,
        int hour,
        List<CardSnapshot> board,
        List<CardSnapshot> skills,
        List<OfferingSnapshot> offerings,
        RunState? runState)
    {
        if (Data.IsInCombat)
            return "Combat";

        // Official state name first (RunState.StateName is the server-pushed ERunState):
        // LevelUp / Pedestal are their own states — the old name-sniffing on CurrentEncounterId
        // missed them whenever the encounter card was absent from Data.Entities.
        var stateName = runState?.StateName.ToString() ?? "";
        if (stateName == "LevelUp")
            return "LevelUp";
        if (stateName == "Pedestal")
            return "Pedestal";
        if (stateName is "EndRunDefeat" or "EndRunVictory" or "Shutdown")
            return "Done";

        if (offerings.Any(o => o.InstanceId.StartsWith("pvp_", StringComparison.OrdinalIgnoreCase))
            || (hour == 6 && Data.SimPvpOpponent != null && offerings.Count == 0))
            return "PvPPrep";
        // ALL combat offerings (not Any): a mixed event+combat deal inside an event screen is
        // ShopOrEvent, matching RunEngine / LegalOracle.InferPhase.
        if (offerings.Count > 0 && offerings.All(o => o.Kind == "CombatEncounterCard"))
            return "PvESelect";

        if (!string.IsNullOrEmpty(runState?.CurrentEncounterId))
        {
            var encId = InstanceId.TryParse(runState!.CurrentEncounterId);
            if (Data.Entities.TryGetValue(encId, out var encCard) && encCard != null)
            {
                var encType = encCard.GetType().Name;
                var encName = encCard.Name ?? "";
                if (encType == "PedestalEncounterCard"
                    || encType.IndexOf("Pedestal", StringComparison.OrdinalIgnoreCase) >= 0)
                    return "Pedestal";
                if (encName.IndexOf("Level Up", StringComparison.OrdinalIgnoreCase) >= 0
                    || encName.IndexOf("LevelUp", StringComparison.OrdinalIgnoreCase) >= 0
                    || encType.IndexOf("LevelUp", StringComparison.OrdinalIgnoreCase) >= 0)
                    return "LevelUp";
                if (encName.IndexOf("Fates", StringComparison.OrdinalIgnoreCase) >= 0
                    || encType.IndexOf("Fates", StringComparison.OrdinalIgnoreCase) >= 0)
                    return "Fates";
            }
        }

        if (offerings.Count > 0
            && offerings.All(o => o.Kind == "EventEncounterCard" || o.Kind == "PedestalEncounterCard"))
            return "EncounterSelect";

        if (day <= 1 && hour <= 1 && board.Count == 0 && skills.Count == 0)
            return "StartRun";

        if (offerings.Count > 0)
            return "ShopOrEvent";
        return "ShopOrEvent";
    }

    private static PvpOpponentPublicSnapshot? ReadPvpOpponent()
    {
        try
        {
            var opp = Data.SimPvpOpponent;
            if (opp == null) return null;
            return new PvpOpponentPublicSnapshot
            {
                Hero = opp.Hero.ToString(),
                Level = opp.Level,
                Victories = unchecked((int)opp.Victories),
            };
        }
        catch
        {
            return null;
        }
    }

    private static List<PveMonsterSnapshot>? ReadPveMonsters(RunState? runState)
    {
        if (runState?.SelectionSet == null) return null;
        var list = new List<PveMonsterSnapshot>();
        int idx = 0;
        foreach (var entry in runState.SelectionSet)
        {
            var instanceId = InstanceId.TryParse(entry);
            if (!Data.Entities.TryGetValue(instanceId, out var card) || card is not CombatEncounterCard comb)
            {
                idx++;
                continue;
            }
            var snap = new PveMonsterSnapshot
            {
                Index = idx,
                TemplateId = comb.TemplateId.ToString(),
                Name = comb.Name ?? "",
                Tier = comb.Tier.ToString(),
            };
            try
            {
                var tmpl = comb.GetTemplate() as BazaarGameShared.Domain.Cards.Encounter.Combat.TCardEncounterCombat;
                if (tmpl != null)
                {
                    snap.RewardGold = tmpl.RewardCombatGold + (int)(tmpl.RewardVictory?.GoldReward ?? 0L);
                    snap.RewardXp = tmpl.RewardCombatXp + (int)(tmpl.RewardVictory?.ExperienceReward ?? 0L);
                }
                var monster = comb.GetMonsterTemplate();
                if (monster != null)
                {
                    if (monster.Player?.Attributes != null)
                    {
                        if (monster.Player.Attributes.TryGetValue(EPlayerAttributeType.HealthMax, out var hp)) snap.MaxHp = hp;
                        if (monster.Player.Attributes.TryGetValue(EPlayerAttributeType.Level, out var lv)) snap.Level = lv;
                    }
                    if (monster.Player?.Hand?.Items != null)
                    {
                        foreach (var it in monster.Player.Hand.Items)
                        {
                            snap.Hand.Add(new Dictionary<string, object?>
                            {
                                ["template_id"] = it.TemplateId.ToString(),
                                ["tier"] = it.Tier.ToString(),
                                ["enchant"] = it.EnchantmentType?.ToString() ?? "",
                                ["socket"] = it.SocketId?.ToString() ?? "",
                                ["attributes"] = it.Attributes?.ToDictionary(kv => kv.Key.ToString(), kv => kv.Value) ?? new Dictionary<string, int>(),
                            });
                        }
                    }
                    if (monster.Player?.Skills != null)
                    {
                        foreach (var sk in monster.Player.Skills)
                        {
                            snap.Skills.Add(new Dictionary<string, object?>
                            {
                                ["template_id"] = sk.TemplateId.ToString(),
                                ["tier"] = sk.Tier.ToString(),
                                ["size"] = "Medium",
                                ["attributes"] = sk.Attributes?.ToDictionary(kv => kv.Key.ToString(), kv => kv.Value) ?? new Dictionary<string, int>(),
                            });
                        }
                    }
                }
            }
            catch { }
            list.Add(snap);
            idx++;
        }
        return list.Count > 0 ? list : null;
    }

    private static bool IsRerollButtonReady()
    {
        try
        {
            var btn = UnityEngine.Object.FindAnyObjectByType<RerollButton>();
            return btn != null && btn.isActiveAndEnabled && btn.IsInteractable && btn.IsEnabled;
        }
        catch
        {
            return false;
        }
    }

    private static bool IsExitButtonReady()
    {
        try
        {
            var btn = UnityEngine.Object.FindAnyObjectByType<ExitButton>();
            return btn != null && btn.isActiveAndEnabled && btn.IsInteractable && btn.IsEnabled;
        }
        catch
        {
            return false;
        }
    }

    private static List<string> CollectTags(Card card)
    {
        var tags = card.Tags?.Select(t => t.ToString()).ToList() ?? new List<string>();
        try
        {
            var tmpl = card.GetTemplate();
            if (tmpl?.HiddenTags != null)
            {
                foreach (var ht in tmpl.HiddenTags)
                {
                    if (ht == EHiddenTag.Unsellable && !tags.Contains("Unsellable"))
                        tags.Add("Unsellable");
                }
            }
        }
        catch { }
        return tags;
    }

    private static CardSnapshot FromItem(ItemCard card, int? socket) =>
        new()
        {
            InstanceId = card.InstanceId.Value,
            TemplateId = card.TemplateId.ToString(),
            Tier = card.Tier.ToString(),
            Size = card.Size.ToString(),
            Enchant = card.Enchantment?.ToString() ?? "",
            Socket = socket,
            Tags = CollectTags(card),
            Attrs = card.Attributes?.ToDictionary(p => p.Key.ToString(), p => p.Value)
                ?? new Dictionary<string, int>(),
        };

    private static CardSnapshot FromGenericCard(Card card, int? socket) =>
        new()
        {
            InstanceId = card.InstanceId.Value,
            TemplateId = card.TemplateId.ToString(),
            Tier = card.Tier.ToString(),
            Size = card.Size.ToString(),
            Enchant = (card as ItemCard)?.Enchantment?.ToString() ?? "",
            Socket = socket,
            Tags = CollectTags(card),
            Attrs = card.Attributes?.ToDictionary(p => p.Key.ToString(), p => p.Value)
                ?? new Dictionary<string, int>(),
        };
}

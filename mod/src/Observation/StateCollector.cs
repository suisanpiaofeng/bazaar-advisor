using System.Collections;
using BazaarGameClient.Domain.Cards;
using BazaarGameClient.Domain.Models;
using BazaarGameClient.Domain.Models.Cards;
using BazaarGameShared.Domain.Cards.Encounter.Combat;
using BazaarGameShared.Domain.Core;
using BazaarGameShared.Domain.Core.Types;
using BazaarGameShared.Domain.Players;
using TheBazaar;
using UnityEngine;

namespace BazaarAdvisor.Observation;

public sealed class ObsFrame
{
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

    public string ComputeSignature() =>
        $"{Hero}|{Day}|{Hour}|{Gold}|{Victories}|{Losses}|{Phase}|{SelectionIsFree}|{CanExit}|"
        + $"B:{string.Join(",", Board.Select(x => $"{x.InstanceId}:{x.Socket}:{x.Tier}"))}"
        + $"|S:{string.Join(",", Stash.Select(x => x.InstanceId))}"
        + $"|K:{string.Join(",", Skills.Select(x => x.InstanceId))}"
        + $"|O:{string.Join(",", Offerings.Select(x => $"{x.InstanceId}:{x.Price}"))}"
        + $"|L:{string.Join(",", LegalActions.Select(x => x.Cmd))}";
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
            int hour = Math.Clamp((int)run.Hour + 1, 1, 6);
            int level = player.GetAttributeValue(EPlayerAttributeType.Level) ?? 1;
            int unlocked = Math.Min(10, 4 + 2 * Math.Max(0, level - 1));
            var offerings = ReadOfferings(runState);
            string phase = InferPhase(day, hour, offerings);

            var frame = new ObsFrame
            {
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
                SelectionIsFree = rules?.SelectionIsFree ?? false,
                CanExit = rules?.CanExit ?? false,
                CanReroll = rules?.RerollRules != null && (runState?.RerollsRemaining ?? 0) > 0,
                RerollCost = unchecked((int)(runState?.RerollCost ?? 2u)),
                PvpOpponentPublic = phase == "PvPPrep" ? ReadPvpOpponent() : null,
                PveMonsters = phase == "PvESelect" ? ReadPveMonsters(runState) : null,
                Board = ReadContainer(player.Hand),
                Stash = ReadContainer(player.Stash),
                Skills = ReadSkills(player),
                Offerings = offerings,
            };

            BuildLegalActions(frame, runState);
            return frame;
        }
        catch
        {
            return null;
        }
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
            foreach (var (socketable, socketId) in cc.Container.GetCardsAndSockets())
            {
                if (socketable is Card c)
                    list.Add(FromGenericCard(c, (int)socketId));
            }
        }
        else if (skillsProp is IEnumerable enumerable)
        {
            int idx = 0;
            foreach (var obj in enumerable)
            {
                if (obj is Card c)
                    list.Add(FromGenericCard(c, idx++));
            }
        }
        return list;
    }

    private static List<OfferingSnapshot> ReadOfferings(RunState? runState)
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

    private static void BuildLegalActions(ObsFrame frame, RunState? runState)
    {
        int id = 0;
        foreach (var off in frame.Offerings)
        {
            string cmd = off.Kind switch
            {
                "Item" => "SelectItem",
                "SkillCard" => "SelectSkill",
                _ => "SelectEncounter",
            };
            if (!frame.SelectionIsFree && (cmd == "SelectItem" || cmd == "SelectSkill") && off.Price > frame.Gold)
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

        if (runState != null && frame.Offerings.Count > 0)
        {
            var rules = runState.SelectionContextRules;
            bool canRerollRule =
                rules?.RerollRules != null
                && (runState.RerollsRemaining ?? 0) > 0
                && frame.Gold >= (runState.RerollCost ?? int.MaxValue);
            if (canRerollRule && IsRerollButtonReady())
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

        bool inCombat = frame.Phase == "Combat" || Data.IsInCombat;
        if (!inCombat && frame.Phase != "StartRun")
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

    private static bool IsCardSellable(CardSnapshot card)
    {
        if (card.Tags.Contains("Unsellable"))
            return false;
        if (card.Attrs.TryGetValue("SellPrice", out var sp) && sp < 0)
            return false;
        return true;
    }

    private static string InferPhase(int day, int hour, List<OfferingSnapshot> offerings)
    {
        if (Data.IsInCombat)
            return "Combat";
        if (offerings.Any(o => o.InstanceId.StartsWith("pvp_", StringComparison.OrdinalIgnoreCase))
            || (hour == 6 && Data.SimPvpOpponent != null && offerings.Count == 0))
            return "PvPPrep";
        if (offerings.Any(o => o.Kind == "CombatEncounterCard"))
            return "PvESelect";
        if (offerings.Count > 0 && offerings.All(o => o.Kind == "EventEncounterCard"))
            return "EncounterSelect";
        if (offerings.Count > 0 && offerings.All(o => o.Kind == "PedestalEncounterCard"))
            return "Pedestal";
        if (offerings.Count > 0)
            return "ShopOrEvent";
        if (day <= 1 && hour <= 1)
            return "StartRun";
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

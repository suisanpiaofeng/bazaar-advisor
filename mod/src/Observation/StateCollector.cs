using System.Collections;
using BazaarGameClient.Domain.Cards;
using BazaarGameClient.Domain.Models;
using BazaarGameClient.Domain.Models.Cards;
using BazaarGameShared.Domain.Core;
using BazaarGameShared.Domain.Core.Types;
using TheBazaar;

namespace BazaarAdvisor.Observation;

public sealed class ObsFrame
{
    public string Hero { get; set; } = "";
    public int Day { get; set; }
    public int Hour { get; set; }
    public int Gold { get; set; }
    public int Income { get; set; }
    public int Level { get; set; }
    public int HealthMax { get; set; }
    public int Prestige { get; set; }
    public int Victories { get; set; }
    public int Losses { get; set; }
    public string Phase { get; set; } = "";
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
            ["health_max"] = HealthMax,
            ["prestige"] = Prestige,
            ["victories"] = Victories,
            ["losses"] = Losses,
            ["phase"] = Phase,
            ["board"] = Board.Select(c => c.ToWireDict()).ToList(),
            ["stash"] = Stash.Select(c => c.ToWireDict()).ToList(),
            ["skills"] = Skills.Select(c => c.ToWireDict()).ToList(),
            ["offerings"] = Offerings.Select(o => o.ToWireDict()).ToList(),
            ["legal_actions"] = LegalActions.Select(a => a.ToWireDict()).ToList(),
        };

    public string ComputeSignature() =>
        $"{Hero}|{Day}|{Hour}|{Gold}|{Victories}|{Losses}|{Phase}|"
        + $"B:{string.Join(",", Board.Select(x => $"{x.InstanceId}:{x.Socket}:{x.Tier}"))}"
        + $"|S:{string.Join(",", Stash.Select(x => x.InstanceId))}"
        + $"|K:{string.Join(",", Skills.Select(x => x.InstanceId))}"
        + $"|O:{string.Join(",", Offerings.Select(x => x.InstanceId))}";
}

public sealed class CardSnapshot
{
    public string InstanceId { get; set; } = "";
    public string TemplateId { get; set; } = "";
    public string Tier { get; set; } = "";
    public string Size { get; set; } = "";
    public string Enchant { get; set; } = "";
    public int? Socket { get; set; }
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

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["slot"] = Slot,
            ["instance_id"] = InstanceId,
            ["template_id"] = TemplateId,
            ["kind"] = Kind,
            ["tier"] = Tier,
            ["size"] = Size,
        };
}

public sealed class LegalActionSnapshot
{
    public int Id { get; set; }
    public string Cmd { get; set; } = "";
    public int? Slot { get; set; }
    public string? TargetInstanceId { get; set; }
    public string Label { get; set; } = "";

    public Dictionary<string, object?> ToWireDict() =>
        new()
        {
            ["id"] = Id,
            ["cmd"] = Cmd,
            ["slot"] = Slot,
            ["target_instance_id"] = TargetInstanceId,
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
            var frame = new ObsFrame
            {
                Hero = player.Hero.ToString(),
                Day = (int)run.Day,
                Hour = (int)run.Hour,
                Victories = unchecked((int)run.Victories),
                Losses = unchecked((int)run.Losses),
                Gold = player.GetAttributeValue(EPlayerAttributeType.Gold) ?? 0,
                Income = player.GetAttributeValue(EPlayerAttributeType.Income) ?? 0,
                Level = player.GetAttributeValue(EPlayerAttributeType.Level) ?? 1,
                HealthMax = player.GetAttributeValue(EPlayerAttributeType.HealthMax) ?? 0,
                Prestige = player.GetAttributeValue(EPlayerAttributeType.Prestige) ?? 0,
                Phase = Data.CurrentState?.GetType().Name ?? "Unknown",
                Board = ReadContainer(player.Hand),
                Stash = ReadContainer(player.Stash),
                Skills = ReadSkills(player),
                Offerings = ReadOfferings(runState),
            };

            BuildLegalActions(frame);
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
            string tier = "";
            string size = "";
            if (card is ItemCard ic)
            {
                tier = ic.Tier.ToString();
                size = ic.Size.ToString();
            }

            list.Add(
                new OfferingSnapshot
                {
                    Slot = slot,
                    InstanceId = card.InstanceId.Value,
                    TemplateId = card.TemplateId.ToString(),
                    Kind = kind,
                    Tier = tier,
                    Size = size,
                }
            );
            slot++;
        }
        return list;
    }

    private static void BuildLegalActions(ObsFrame frame)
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
            frame.LegalActions.Add(
                new LegalActionSnapshot
                {
                    Id = id++,
                    Cmd = cmd,
                    Slot = off.Slot,
                    TargetInstanceId = off.InstanceId,
                    Label = $"{cmd}[{off.Slot}] {off.Tier} {off.Kind}",
                }
            );
        }

        if (frame.Offerings.Count > 0)
        {
            frame.LegalActions.Add(
                new LegalActionSnapshot
                {
                    Id = id++,
                    Cmd = "Reroll",
                    Label = "Reroll",
                }
            );
            frame.LegalActions.Add(
                new LegalActionSnapshot
                {
                    Id = id++,
                    Cmd = "ExitCurrentState",
                    Label = "Exit / Continue",
                }
            );
        }

        foreach (var item in frame.Board)
        {
            frame.LegalActions.Add(
                new LegalActionSnapshot
                {
                    Id = id++,
                    Cmd = "SellCard",
                    TargetInstanceId = item.InstanceId,
                    Label = $"Sell Board[{item.Socket}] ({item.Tier})",
                }
            );
        }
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
            Attrs = card.Attributes?.ToDictionary(p => p.Key.ToString(), p => p.Value)
                ?? new Dictionary<string, int>(),
        };

    private static CardSnapshot FromGenericCard(Card card, int? socket) =>
        new()
        {
            InstanceId = card.InstanceId.Value,
            TemplateId = card.TemplateId.ToString(),
            Socket = socket,
            Attrs = card.Attributes?.ToDictionary(p => p.Key.ToString(), p => p.Value)
                ?? new Dictionary<string, int>(),
        };
}

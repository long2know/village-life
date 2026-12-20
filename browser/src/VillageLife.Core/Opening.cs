using System.Text.Json.Serialization;

namespace VillageLife.Core;

[JsonConverter(typeof(JsonStringEnumConverter<OpeningStage>))]
public enum OpeningStage { Founders, Shelter, ShelterComplete, GatherWater, WaterComplete, FreePlay }

public sealed record OpeningProgress(OpeningStage Stage, string[] Named, string[] Housed);
public sealed record OpeningGuide(string Title, string Detail, string? Target = null, string? Founder = null);

public sealed partial class Village
{
    private static readonly Stock OpeningStock = new(2, 0, 0);

    public static Village NewOpening(long now)
    {
        var village = New(now);
        village.state = village.state with
        {
            Version = 2,
            Stock = OpeningStock,
            Opening = new(OpeningStage.Founders, [], []),
        };
        return village;
    }

    private OpeningGuide? Guide() => state.Opening switch
    {
        null or { Stage: OpeningStage.FreePlay } => null,
        { Stage: OpeningStage.Founders } progress => new("Meet the founders",
            "Two travellers reach the brook at dusk. Choose their names or keep the ones below.",
            Founder: state.Residents.First(person => !progress.Named.Contains(person.Id)).Id),
        { Stage: OpeningStage.Shelter } progress => new("Shelter",
            $"Select the Wayside cabin and move both founders in, one at a time. {progress.Housed.Length} of 2 beds filled.", "home"),
        { Stage: OpeningStage.ShelterComplete } => new("Shelter complete",
            $"Both beds are taken. Your new home has storage for {Capacity} of each supply."),
        { Stage: OpeningStage.GatherWater } => new("Gather Water",
            "Choose the hill spring, assign a founder, then collect the filled jugs when the work is ready.", "spring"),
        { Stage: OpeningStage.WaterComplete } => new("Water collected",
            $"{state.Stock.Water} jugs are in the pantry. You're ready to explore the valley. Meals begin when you continue."),
        _ => throw new InvalidDataException("Unrecognized opening stage."),
    };

    private Turn PlayOpening(OpeningProgress opening, string verb, string site, string id, string value)
    {
        switch (opening.Stage)
        {
            case OpeningStage.Founders when verb == "name":
                var name = value.Trim();
                if (!ValidName(name))
                    return new(false, "Enter a name with 1 to 18 printable characters.");
                if (!state.Residents.Any(person => person.Id == id) || opening.Named.Contains(id))
                    return new(false, "Choose a founder who still needs a name.");
                string[] named = [.. opening.Named, id];
                state = state with
                {
                    Residents = state.Residents.Select(person => person.Id == id ? person with { Name = name } : person).ToArray(),
                    Opening = opening with { Named = named, Stage = named.Length == 2 ? OpeningStage.Shelter : OpeningStage.Founders },
                };
                return new(true, $"Welcome, {name}!");

            case OpeningStage.Shelter when verb == "house" && site == "home":
                if (!opening.Named.Contains(id) || opening.Housed.Contains(id))
                    return new(false, "Choose a founder who still needs a bed.");
                string[] housed = [.. opening.Housed, id];
                state = state with
                {
                    Home = housed.Length == 2,
                    Opening = opening with { Housed = housed, Stage = housed.Length == 2 ? OpeningStage.ShelterComplete : OpeningStage.Shelter },
                };
                return new(true, state.Home ? "Both founders have a home." : "One bed filled. One more to go.");

            case OpeningStage.ShelterComplete when verb == "continue":
                state = state with { Opening = opening with { Stage = OpeningStage.GatherWater } };
                return new(true, "Choose the hill spring to gather water.");

            case OpeningStage.GatherWater when site == "spring":
                if (verb == "start") return Start(site, id);
                if (verb == "cancel") return Cancel(site);
                if (verb != "collect") break;
                var collection = Collect(site);
                if (collection.Changed)
                    state = state with { Opening = opening with { Stage = OpeningStage.WaterComplete } };
                return collection;

            case OpeningStage.WaterComplete when verb == "continue":
                state = state with { Opening = opening with { Stage = OpeningStage.FreePlay } };
                return new(true, "Your village is ready. Choose your next project.");
        }
        return new(false, "Finish the current journal task first.");
    }

    private static void ValidateOpening(VillageSave save, OpeningProgress opening)
    {
        static bool FounderIds(string[] ids) => ids is { Length: <= 2 } &&
            ids.All(id => id is "iona" or "bram") && ids.Distinct().Count() == ids.Length;

        if (!FounderIds(opening.Named) || !FounderIds(opening.Housed))
            throw new InvalidDataException("Invalid founder assignments.");

        int named = opening.Named.Length, housed = opening.Housed.Length;
        bool settled = named == 2 && housed == 2;
        bool valid = opening.Stage switch
        {
            OpeningStage.Founders => named < 2 && housed == 0 && save.Revision == named,
            OpeningStage.Shelter => named == 2 && housed < 2 && save.Revision == named + housed,
            OpeningStage.ShelterComplete => settled && save.Revision == 4,
            // Each cancelled water assignment adds a start/cancel pair without advancing the journal.
            OpeningStage.GatherWater => settled && save.Revision >= 5 + save.Work.Length &&
                (save.Revision - 5 - save.Work.Length) % 2 == 0,
            OpeningStage.WaterComplete => settled && save.Revision >= 7 && save.Revision % 2 == 1,
            OpeningStage.FreePlay => settled && save.Revision >= 8,
            _ => false,
        };
        if (!valid || save.Home != settled)
            throw new InvalidDataException("The opening does not match the household.");
        if (opening.Stage == OpeningStage.FreePlay) return;

        var expected = opening.Stage == OpeningStage.WaterComplete ? OpeningStock.Add(Jobs["draw"].Reward) : OpeningStock;
        if (save.Stock != expected || save.Residents.Length != 2 || save.Crossing || save.Garden ||
            save.Work.Any(work => work?.Pending != Jobs["draw"].Reward) ||
            save.Work.Length != 0 && (opening.Stage != OpeningStage.GatherWater || save.Work is not [{ Job: "draw" }]))
            throw new InvalidDataException("Unexpected supplies or work during the opening.");
    }
}

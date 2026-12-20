namespace VillageLife.Core;

public sealed partial class Village
{
    private const long MealInterval = 95_000;
    private const long MaximumClock = 253_402_300_000_000;
    private const int MaxResidents = 4;
    private readonly record struct Site(string Id, string Title, string Description, double X, double Y);
    private sealed record Job(string Id, string Site, string Verb, string Skill, int Seconds, Stock Cost, Stock Reward);

    private static readonly Site[] Sites =
    [
        new("spring", "Hill spring", "Fill jugs with fresh water for meals and planting.", 2, 2),
        new("berries", "Berry thicket", "Pick fruit for the village pantry.", 1, 6),
        new("pine", "Pine stand", "Gather fallen timber for your building projects.", 5, 1),
        new("home", "Hearth clearing", "A warm home makes room for a growing household.", 4, 5),
        new("bridge", "Brook crossing", "Restore the footbridge to reach the far bank.", 6, 3),
        new("fish", "Fishing bank", "Fish the quiet deeper water on the far bank.", 9, 1),
        new("garden", "Garden terrace", "Plant and tend a vegetable patch for the household.", 10, 5),
        new("family", "Evening hearth", "When the household is secure, welcome a new villager.", 4, 8),
    ];

    private static readonly Dictionary<string, Job> Jobs = new Job[]
    {
        new("draw", "spring", "Fill jugs", "Angling", 5, Stock.Empty, new(0, 5, 0)),
        new("gather", "berries", "Gather berries", "Foraging", 6, Stock.Empty, new(5, 0, 0)),
        new("chop", "pine", "Gather timber", "Building", 7, Stock.Empty, new(0, 0, 4)),
        new("build", "home", "Raise a cottage", "Building", 9, new(0, 0, 4), Stock.Empty),
        new("repair", "bridge", "Repair the bridge", "Building", 10, new(0, 0, 6), Stock.Empty),
        new("cast", "fish", "Catch fish", "Angling", 7, Stock.Empty, new(7, 0, 0)),
        new("plant", "garden", "Plant the garden", "Foraging", 9, new(0, 3, 2), Stock.Empty),
        new("harvest", "garden", "Harvest vegetables", "Foraging", 7, new(0, 1, 0), new(8, 0, 0)),
        new("welcome", "family", "Welcome a child", "Foraging", 8, new(4, 4, 0), Stock.Empty),
    }.ToDictionary(job => job.Id, StringComparer.Ordinal);

    private VillageSave state;
    private int Capacity => state.Home ? 24 : 12;

    private Village(VillageSave state) => this.state = state;

    public static Village New(long now)
    {
        CheckClock(now);
        return new(new(1, 0, now, now + MealInterval, 68, new(2, 2, 0), false, false, false,
            [new("iona", "Iona", "Foraging", 0), new("bram", "Bram", "Building", 0)], []));
    }

    public static Village Open(string json) => new(VillageSaves.Read(json));
    public string Save() => VillageSaves.Write(state);
    public long Revision => state.Revision;

    public VillageView View(long now)
    {
        // Reads project the clock without changing the checkpoint or revision.
        var view = new Village(At(now));
        return new(view.state.Clock, view.state, view.Capacity, view.Chapter(),
            Sites.Select(view.Describe).ToArray(), view.Guide());
    }

    public Turn Act(string verb, string site, string resident, string value, long now)
    {
        var next = new Village(At(now));
        var result = next.state.Opening is { Stage: not OpeningStage.FreePlay } opening
            ? next.PlayOpening(opening, verb, site, resident, value)
            : verb switch
            {
                "start" => next.Start(site, resident),
                "collect" => next.Collect(site),
                "cancel" => next.Cancel(site),
                "rename" => next.Rename(resident, value),
                _ => new(false, "That action is not available."),
            };
        if (result.Changed)
            state = next.state with { Revision = state.Revision + 1 };
        return result;
    }

    private VillageSave At(long now)
    {
        CheckClock(now);
        now = Math.Max(now, state.Clock);
        // Long breaks during the introduction must not spend supplies the player hasn't learned to gather.
        if (state.Opening is { Stage: not OpeningStage.FreePlay })
            return state with { Clock = now, NextMeal = now + MealInterval };

        var stock = state.Stock;
        var morale = state.Morale;
        var nextMeal = state.NextMeal;
        if (now >= nextMeal)
        {
            var intervals = (now - nextMeal) / MealInterval + 1;
            for (var i = 0; i < Math.Min(3, intervals); i++)
            {
                var people = state.Residents.Length;
                var served = stock.Food >= people && stock.Water >= people;
                stock = stock.Pay(new(Math.Min(people, stock.Food), Math.Min(people, stock.Water), 0));
                morale = Math.Clamp(morale + (served ? (state.Home ? 8 : 3) : -9), 0, 100);
            }
            nextMeal += intervals * MealInterval;
        }
        return state with { Clock = now, Stock = stock, Morale = morale, NextMeal = nextMeal };
    }

    private int Chapter() => state.Residents.Length > 2 ? 5 : state.Garden ? 4 : state.Crossing ? 3 :
        state.Home ? 2 : state.Stock.Wood >= 4 || state.Work.Any(work => work.Job == "build") ? 1 : 0;

    private Job? JobAt(string site) => site switch
    {
        "spring" => Jobs["draw"],
        "berries" => Jobs["gather"],
        "pine" => Jobs["chop"],
        "home" when !state.Home => Jobs["build"],
        "bridge" when !state.Crossing => Jobs["repair"],
        "fish" => Jobs["cast"],
        "garden" => Jobs[state.Garden ? "harvest" : "plant"],
        "family" when state.Residents.Length < MaxResidents => Jobs["welcome"],
        _ => null,
    };

    private string Gate(string site) => site switch
    {
        _ when state.Opening?.Stage == OpeningStage.Founders => "Confirm both founders first.",
        _ when state.Opening?.Stage == OpeningStage.Shelter && site != "home" => "Settle both founders in the cabin first.",
        _ when state.Opening?.Stage is OpeningStage.ShelterComplete or OpeningStage.WaterComplete => "Continue from the journal first.",
        _ when state.Opening?.Stage == OpeningStage.GatherWater && site != "spring" => "Gather water at the spring first.",
        "bridge" when !state.Home => "Build the cottage first.",
        "fish" or "garden" when !state.Crossing => "Repair the bridge to reach the far bank.",
        "family" when !state.Garden => "Plant the garden before growing the household.",
        _ => "",
    };

    private SiteView Describe(Site site)
    {
        if (site.Id == "home" && state.Opening is not null)
            return new(site.Id, "Wayside cabin", state.Home ? "Both founders live here." : "There is room for two by the hearth.",
                site.X, site.Y, state.Home ? "" : "Move in", Gate(site.Id), 0, "", Stock.Empty, Stock.Empty, null);

        var work = state.Work.FirstOrDefault(item => item.Site == site.Id);
        var job = work is null ? JobAt(site.Id) : Jobs[work.Job];
        return new(site.Id, site.Title, site.Description, site.X, site.Y, job?.Verb ?? "",
            Gate(site.Id), job?.Seconds ?? 0, job?.Skill ?? "", job?.Cost ?? Stock.Empty, job?.Reward ?? Stock.Empty, work);
    }

    private Turn Start(string site, string id)
    {
        var job = JobAt(site);
        if (job is null)
            return new(false, "There is no work to assign here.");
        var gate = Gate(site);
        if (gate.Length != 0)
            return new(false, gate);
        var resident = state.Residents.FirstOrDefault(item => item.Id == id);
        if (resident is null || resident.GrownAt > state.Clock)
            return new(false, "Choose an adult villager.");
        if (state.Work.Any(work => work.Site == site))
            return new(false, "Collect the current work here first.");
        if (state.Work.Any(work => work.Resident == id))
            return new(false, $"{resident.Name} already has work.");
        if (!state.Stock.CanPay(job.Cost))
            return new(false, "Gather the supplies shown below before starting.");

        var duration = Duration(job, resident);
        var work = new Work(job.Id, site, id, state.Clock, state.Clock + duration, job.Reward);
        state = state with { Stock = state.Stock.Pay(job.Cost), Work = [.. state.Work, work] };
        return new(true, $"{resident.Name} started: {job.Verb.ToLowerInvariant()}.");
    }

    private static long Duration(Job job, Resident resident) =>
        job.Seconds * (job.Skill == resident.Skill ? 750L : 1000L);

    private Turn Cancel(string site)
    {
        var work = state.Work.FirstOrDefault(item => item.Site == site);
        if (work is null)
            return new(false, "There is no work to cancel here.");
        if (work.End <= state.Clock)
            return new(false, "The work is finished. Collect it instead.");

        var cost = Jobs[work.Job].Cost;
        var stock = state.Stock.Add(cost);
        if (stock != stock.Fit(Capacity))
            return new(false, "Make room in the pantry for the returned supplies first.");

        state = state with { Stock = stock, Work = Without(work) };
        return new(true, cost.IsEmpty ? "Work cancelled. The villager is free." :
            "Work cancelled. Your supplies were returned, and the villager is free.");
    }

    private Turn Collect(string site)
    {
        var work = state.Work.FirstOrDefault(item => item.Site == site);
        if (work is null)
            return new(false, "There is nothing to collect here.");
        if (work.End > state.Clock)
            return new(false, "This work isn't ready yet.");

        var job = Jobs[work.Job];
        if (!job.Reward.IsEmpty)
        {
            var stock = state.Stock.Add(work.Pending).Fit(Capacity);
            var received = stock.Pay(state.Stock);
            if (received.IsEmpty)
                return new(false, "Storage is full. Leave this work for later.");
            var remaining = work.Pending.Pay(received);
            state = state with
            {
                Stock = stock,
                Work = remaining.IsEmpty ? Without(work) :
                    state.Work.Select(item => item == work ? work with { Pending = remaining } : item).ToArray(),
            };
            return new(true, remaining.IsEmpty ? "Supplies added to the pantry." :
                "Collected what fits. The rest is still at the work site.");
        }

        var message = job.Id switch
        {
            "build" => "The cottage is ready. Storage is now 24 of each supply.",
            "repair" => "The crossing is open. You can fish and plant on the far bank.",
            "plant" => "The garden is planted. Tend it for a renewable food supply.",
            "welcome" => state.Residents.Length == 2
                ? "The household welcomed Fern. The first chapter is complete!"
                : "The household welcomed Wren. Willowbank is at full capacity.",
            _ => throw new InvalidOperationException("Unexpected project completion."),
        };
        state = state with
        {
            Work = Without(work),
            Home = state.Home || job.Id == "build",
            Crossing = state.Crossing || job.Id == "repair",
            Garden = state.Garden || job.Id == "plant",
            Residents = job.Id == "welcome" ? [.. state.Residents, NewChild()] : state.Residents,
        };
        return new(true, message);
    }

    private Work[] Without(Work work) => state.Work.Where(item => item != work).ToArray();

    private Resident NewChild() => state.Residents.Length == 2
        ? new("fern", "Fern", "Angling", state.Clock + 60_000)
        : new("wren", "Wren", "Foraging", state.Clock + 60_000);

    private Turn Rename(string id, string value)
    {
        var resident = state.Residents.FirstOrDefault(item => item.Id == id);
        var name = value.Trim();
        if (resident is null || !ValidName(name))
            return new(false, "Enter a name with 1 to 18 printable characters.");
        if (name == resident.Name)
            return new(false, "The name has not changed.");
        state = state with
        {
            Residents = state.Residents.Select(item => item == resident ? item with { Name = name } : item).ToArray(),
        };
        return new(true, $"Villager renamed to {name}.");
    }

    private static bool ValidName(string? name) => name is { Length: >= 1 and <= 18 } &&
        name.AsSpan().Trim().SequenceEqual(name) && !name.Any(char.IsControl);

    private static void CheckClock(long clock)
    {
        if (clock < 0 || clock > MaximumClock)
            throw new ArgumentOutOfRangeException(nameof(clock), "The village clock is out of range.");
    }

    internal static void Validate(VillageSave save)
    {
        if ((save.Version, save.Opening) is not ((1, null) or (2, not null)) || save.Revision is < 0 or >= int.MaxValue ||
            save.Clock is < 0 or > MaximumClock || save.NextMeal <= save.Clock ||
            save.NextMeal > save.Clock + MealInterval || save.Morale is < 0 or > 100 ||
            save.Stock is null || save.Stock != save.Stock.Fit(save.Home ? 24 : 12) ||
            save.Crossing && !save.Home || save.Garden && !save.Crossing ||
            save.Residents is not { Length: >= 2 and <= MaxResidents } || save.Residents.Length > 2 && !save.Garden ||
            save.Work is null || save.Work.Length > save.Residents.Length)
            throw new InvalidDataException("The save does not describe a valid Willowbank village.");

        string[] ids = ["iona", "bram", "fern", "wren"];
        string[] skills = ["Foraging", "Building", "Angling", "Foraging"];
        for (var i = 0; i < save.Residents.Length; i++)
        {
            var person = save.Residents[i];
            if (person is null || person.Id != ids[i] || person.Skill != skills[i] || !ValidName(person.Name) ||
                (i < 2 ? person.GrownAt != 0 : person.GrownAt <= 0 || person.GrownAt > save.Clock + 60_000))
                throw new InvalidDataException("The save contains an invalid resident.");
        }

        if (save.Opening is { } opening)
            ValidateOpening(save, opening);

        var village = new Village(save);
        var sites = new HashSet<string>(StringComparer.Ordinal);
        var residents = new HashSet<string>(StringComparer.Ordinal);
        foreach (var work in save.Work)
        {
            if (work?.Job is null || !Jobs.TryGetValue(work.Job, out var job) || work.Site != job.Site ||
                village.JobAt(work.Site) != job || village.Gate(work.Site).Length != 0 ||
                !sites.Add(work.Site) || work.Resident is null || !residents.Add(work.Resident) ||
                save.Residents.FirstOrDefault(person => person.Id == work.Resident) is not { } resident ||
                work.Start < resident.GrownAt || work.Start > save.Clock || work.End != work.Start + Duration(job, resident) ||
                work.Pending is null || work.Pending != work.Pending.Fit(24) || !job.Reward.CanPay(work.Pending) ||
                (work.End > save.Clock && work.Pending != job.Reward) || work.Pending.IsEmpty != job.Reward.IsEmpty)
                throw new InvalidDataException("The save contains an invalid work assignment.");
        }
    }
}

using System.Text.Json.Nodes;
using VillageLife.Core;

const long start = 1_000_000;
var now = start;
var village = Village.New(now);
VillageView View() => village.View(now);
Turn Start(string site, string worker) => village.Act("start", site, worker, "", now);
Turn Collect(string site) => village.Act("collect", site, "", "", now);
Turn Cancel(string site) => village.Act("cancel", site, "", "", now);
Work Active(string site) => View().Village.Work.Single(work => work.Site == site);

Require(!Start("fish", "iona").Changed && !Start("home", "bram").Changed, "Cannot skip the crossing or pay with missing timber");
Require(Start("pine", "bram").Changed, "Start timber");
var timber = Active("pine");
Require(timber.End - timber.Start == 5_250, "Building skill speeds up timber work by a quarter");
Require(!Start("spring", "bram").Changed && Start("berries", "iona").Changed, "One job per villager; independent jobs can overlap");
var checkpoint = village.Save();
village = Village.Open(checkpoint);
now = timber.End - 1;
Require(!Collect("pine").Changed && village.Save() == checkpoint, "Early collection neither grants stock nor edits the save");
now++;
Require(Collect("pine").Changed && !Collect("pine").Changed, "Work is claimable at its deadline exactly once");
Require(Collect("berries").Changed && View().Village.Stock == new Stock(7, 2, 4), "Collect rewards rather than auto-granting them");

void Job(string site, string worker)
{
    Require(Start(site, worker).Changed, $"Start {site}");
    now = Active(site).End;
    Require(Collect(site).Changed, $"Collect {site}");
    village = Village.Open(village.Save());
}

Require(Start("home", "bram").Changed && View().Chapter == 1, "The chapter does not regress when paying for the cottage");
now = Active("home").End;
Require(Collect("home").Changed && View().Capacity == 24, "Only completing the cottage expands storage");
Job("pine", "bram");
Job("pine", "bram");
Job("bridge", "bram");
Require(View().Sites.Single(site => site.Id == "fish").Lock == "", "The rebuilt bridge opens the far bank");
Job("spring", "iona");
Job("garden", "iona");
Job("family", "iona");
Require(View().Chapter == 5 && View().Village is { Home: true, Crossing: true, Garden: true }, "Complete all settlement milestones");
Require(View().Village.Residents.Length == 3 && !Start("fish", "fern").Changed, "A child joins the household but cannot work yet");
Require(village.Act("rename", "", "fern", "  Ash  ", now).Changed && View().Village.Residents[2].Name == "Ash", "Villager name round trip and trimming");
Job("spring", "bram");
Job("fish", "iona");
Job("garden", "iona");
var saved = village.Save();
now = View().Village.Residents[2].GrownAt;
Require(View().Village.Stock.Food < Village.Open(saved).View(start).Village.Stock.Food, "One offline meal consumes supplies");
Require(village.Save() == saved, "Clock projection does not change the persisted revision");
Require(Start("fish", "fern").Changed && Active("fish").End - now == 5_250, "Grown child can work and use their skill");
var corrupted = JsonNode.Parse(village.Save())!.AsObject();
corrupted["work"]![0]!["job"] = "not-a-job";
try
{
    _ = Village.Open(corrupted.ToJsonString());
    throw new Exception("Invalid assignment was accepted");
}
catch (InvalidDataException) { }

now = start;
village = Village.New(now);
Job("spring", "iona");
Job("spring", "iona");
Require(Start("spring", "iona").Changed, "Start drawing water at capacity");
now = Active("spring").End;
Require(!Collect("spring").Changed && Active("spring").Pending.Water == 5, "A full pantry leaves the whole reward at the site");
now = View().Village.NextMeal;
Require(Collect("spring").Changed && Active("spring").Pending.Water == 3, "Meal makes space for a partial collection");
village = Village.Open(village.Save());
Require(View().Village.Stock.Water == 12 && View().Village.Stock.Food == 0, "Save preserves both stock and pending remainder");
now += 10 * 95_000;
Require(View().Village.Stock.Water == 6, "Offline care charges at most three meal intervals");
Require(Collect("spring").Changed && View().Village.Stock.Water == 9 && View().Village.Work.Length == 0, "Only the remaining reward is granted after reopening");

now = start;
village = Village.New(now);
Job("pine", "bram");
Require(Start("home", "bram").Changed, "Start a paid cottage assignment");
Require(Cancel("home").Changed && !Cancel("home").Changed, "Cancel an active assignment exactly once");
village = Village.Open(village.Save());
Require(View().Village is { Home: false, Work.Length: 0 } && View().Village.Stock.Wood == 4,
    "Cancellation refunds the cost, releases the worker, and does not complete the cottage");
Job("pine", "bram");
Job("pine", "bram");
Require(Start("home", "iona").Changed, "Start the cottage again");
var finish = Active("home").End;
Job("pine", "bram");
var full = village.Save();
Require(now < finish && !Cancel("home").Changed && village.Save() == full, "A full pantry rejects cancellation without losing timber");
now = finish;
Require(!Cancel("home").Changed && Collect("home").Changed, "At the deadline only collection is allowed");
Console.WriteLine("PASS: Willowbank rules, full chapter, deadline, cancellation, stock overflow, offline care, and save validation");

CheckOpening();

static void CheckOpening()
{
    long time = 1_000_000;
    var game = Village.NewOpening(time);
    VillageSave State() => game.View(time).Village;
    OpeningStage Stage() => State().Opening!.Stage;
    bool Act(string verb, string site = "", string id = "", string value = "") =>
        game.Act(verb, site, id, value, time).Changed;
    void Reload() => game = Village.Open(game.Save());

    var fresh = game.Save();
    time += 86_400_000;
    Require(Stage() == OpeningStage.Founders && State().Revision == 0 && State().Stock.Water == 0,
        "An unattended village starts at naming with no water");
    Require(!Act("continue") && !Act("house", "home", "iona") && !Act("start", "spring", "iona") &&
        !Act("name", "", "iona", "  ") && game.Save() == fresh, "Cannot skip naming or submit an empty name");
    Require(Act("name", "", "iona", "  Lea  ") && !Act("name", "", "iona", "Again"), "Confirm each founder once");
    Reload();
    Require(State().Residents[0].Name == "Lea" && Act("name", "", "bram", "Bram") && Stage() == OpeningStage.Shelter,
        "A confirmed custom name persists; the other founder may keep their default");
    Require(!Act("house", "spring", "bram") && !Act("house", "home", "unknown") && Act("house", "home", "bram"),
        "The player must choose a founder and the right shelter");
    Reload();
    Require(!State().Home && !Act("house", "home", "bram") && !Act("start", "spring", "iona"),
        "One occupied bed is not a completed shelter");
    Require(Act("house", "home", "iona") && Stage() == OpeningStage.ShelterComplete && State().Home, "Both founders settled");
    Reload();
    Require(!Act("start", "spring", "iona") && Act("continue") && !Act("continue") && !Act("start", "pine", "iona"),
        "Shelter needs acknowledgement before gathering and cannot advance again");
    Require(Act("start", "spring", "iona") && Act("cancel", "spring") && !Act("collect", "spring") &&
        Stage() == OpeningStage.GatherWater, "Cancellation leaves the water task unearned");
    Require(Act("start", "spring", "bram"), "Assign water gathering");
    var job = State().Work.Single();
    Reload();
    time = job.End - 1;
    Require(!Act("collect", "spring") && State().Stock.Water == 0, "A reloaded task still has its deadline");
    time++;
    Require(Stage() == OpeningStage.GatherWater && State().Stock.Water == 0 && !Act("cancel", "spring"),
        "The deadline enables collection without granting a reward");
    Require(Act("collect", "spring") && !Act("collect", "spring"), "Collection is exactly once");
    Reload();
    Require(Stage() == OpeningStage.WaterComplete && State().Stock.Water == 5 && State().Work.Length == 0,
        "Water completion and supplies survive a reload");
    Require(Act("continue") && Stage() == OpeningStage.FreePlay && Act("start", "pine", "iona"),
        "Finishing the introduction enables ordinary village play");
    Reload();

    var forged = JsonNode.Parse(fresh)!.AsObject();
    forged["opening"]!["stage"] = "WaterComplete";
    try
    {
        Village.Open(forged.ToJsonString());
        throw new InvalidOperationException("An unearned opening checkpoint was accepted");
    }
    catch (InvalidDataException) { }
    Console.WriteLine("PASS: guided founders, housing, water assignment, deadline, collection and resume");
}

static void Require(bool condition, string description)
{
    if (!condition)
        throw new InvalidOperationException(description);
}

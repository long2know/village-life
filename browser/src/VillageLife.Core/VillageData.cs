using System.Text.Json;
using System.Text.Json.Serialization;

namespace VillageLife.Core;

public sealed record Stock(int Food, int Water, int Wood)
{
    public static Stock Empty { get; } = new(0, 0, 0);
    public bool CanPay(Stock cost) => Food >= cost.Food && Water >= cost.Water && Wood >= cost.Wood;
    public Stock Pay(Stock cost) => new(Food - cost.Food, Water - cost.Water, Wood - cost.Wood);
    public Stock Add(Stock amount) => new(Food + amount.Food, Water + amount.Water, Wood + amount.Wood);
    public Stock Fit(int limit) => new(Math.Clamp(Food, 0, limit), Math.Clamp(Water, 0, limit), Math.Clamp(Wood, 0, limit));
    [JsonIgnore]
    public bool IsEmpty => this == Empty;
}

public sealed record Resident(string Id, string Name, string Skill, long GrownAt);
public sealed record Work(string Job, string Site, string Resident, long Start, long End, Stock Pending);
public sealed record VillageSave(int Version, long Revision, long Clock, long NextMeal, int Morale,
    Stock Stock, bool Home, bool Crossing, bool Garden, Resident[] Residents, Work[] Work,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] OpeningProgress? Opening = null);

public sealed record SiteView(string Id, string Title, string Description, double X, double Y,
    string Action, string Lock, int Seconds, string Skill, Stock Cost, Stock Reward, Work? Work);
public sealed record VillageView(long Now, VillageSave Village, int Capacity, int Chapter, SiteView[] Sites,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] OpeningGuide? Guide);
public sealed record Turn(bool Changed, string Message);

[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.CamelCase,
    RespectRequiredConstructorParameters = true, UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow)]
[JsonSerializable(typeof(VillageSave))]
[JsonSerializable(typeof(VillageView))]
[JsonSerializable(typeof(Turn))]
public sealed partial class VillageJson : JsonSerializerContext;

public static class VillageSaves
{
    public const int MaxBytes = 32_768;

    public static VillageSave Read(string json)
    {
        if (json.Length > MaxBytes)
            throw new InvalidDataException("The village save is too large.");
        var save = JsonSerializer.Deserialize(json, VillageJson.Default.VillageSave)
            ?? throw new InvalidDataException("The village save is empty.");
        Village.Validate(save);
        return save;
    }

    public static string Write(VillageSave save) => JsonSerializer.Serialize(save, VillageJson.Default.VillageSave);
}

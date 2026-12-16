using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using System.Text.Json;
using VillageLife.Core;

namespace VillageLife.Browser;

[SupportedOSPlatform("browser")]
public static partial class Browser
{
    private static Village? village;
    private static Village Current => village ?? throw new InvalidOperationException("No village is open.");

    public static void Main() { }

    [JSExport]
    public static void NewGame(double now) => village = Village.New((long)now);

    [JSExport]
    public static void Restore(string json) => village = Village.Open(json);

    [JSExport]
    public static string Read(double now) => JsonSerializer.Serialize(Current.View((long)now), VillageJson.Default.VillageView);

    [JSExport]
    public static string Perform(string verb, string site, string resident, string value, double now) =>
        JsonSerializer.Serialize(Current.Act(verb, site, resident, value, (long)now), VillageJson.Default.Turn);

    [JSExport]
    public static string Save() => Current.Save();
}

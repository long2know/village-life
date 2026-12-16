using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;

namespace VillageLife.Client;

[SupportedOSPlatform("browser")]
public static partial class Client
{
    private static double serverSeconds;
    private static double sampledAt;
    private static double? suspendedAt;
    private static double suspendedTime;

    public static void Main() { }

    [JSExport]
    public static void SyncClock(double seconds, double timestamp)
    {
        if (!double.IsFinite(seconds) || !double.IsFinite(timestamp))
            throw new ArgumentException("Missing or invalid server clock sample.");
        serverSeconds = seconds;
        sampledAt = timestamp;
    }

    // Server deadlines keep advancing while the tab's animation clock is paused.
    [JSExport]
    public static double ServerTime(double timestamp) =>
        serverSeconds + Math.Max(0, timestamp - sampledAt) / 1000;

    [JSExport]
    public static double SecondsLeft(double deadline, double timestamp) =>
        Math.Max(0, Math.Ceiling(deadline - ServerTime(timestamp)));

    [JSExport]
    public static void SetHidden(bool hidden, double timestamp)
    {
        if (hidden)
        {
            Contacts.Clear();
            suspendedAt ??= timestamp;
        }
        else if (suspendedAt is double start)
        {
            suspendedTime += Math.Max(0, timestamp - start);
            suspendedAt = null;
        }
    }

    [JSExport]
    public static double AnimationTime(double timestamp) => (suspendedAt ?? timestamp) - suspendedTime;
}

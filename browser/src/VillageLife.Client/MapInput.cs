using System.Runtime.InteropServices.JavaScript;

namespace VillageLife.Client;

public static partial class Client
{
    private const double TapSlop = 6;
    private static readonly Camera Map = new();
    private static readonly Dictionary<int, (double X, double Y)> Contacts = [];
    private static double travel;
    private static bool pinched;

    private static double[] View() => [Map.X, Map.Y, Map.Scale];

    [JSExport]
    public static double[] SetBounds(double left, double top, double right, double bottom)
    {
        Map.Bounds(left, top, right, bottom);
        return View();
    }

    [JSExport]
    public static double[] SavedView(double x, double y, double width)
    {
        Contacts.Clear();
        Map.Reset(x, y, width);
        return View();
    }

    [JSExport]
    public static double[] WholeArea(double width, double height)
    {
        Contacts.Clear();
        Map.Fit(width, height);
        return View();
    }

    [JSExport]
    public static double[] Pan(double dx, double dy)
    {
        Map.Pan(dx, dy);
        return View();
    }

    [JSExport]
    public static double[] Zoom(double factor, double offsetX, double offsetY)
    {
        Map.Zoom(factor, offsetX, offsetY);
        return View();
    }

    [JSExport]
    public static bool PointerDown(int id, double x, double y)
    {
        if (Contacts.Count >= 2 || !Contacts.TryAdd(id, (x, y))) return false;
        pinched = Contacts.Count == 2;
        travel = 0;
        return true;
    }

    [JSExport]
    public static double[] PointerMove(int id, double x, double y)
    {
        if (!Contacts.TryGetValue(id, out var previous)) return View();
        double dx = x - previous.X, dy = y - previous.Y;
        if (Contacts.Count == 1)
        {
            travel += double.Hypot(dx, dy);
            Map.Pan(dx, dy);
        }
        else
        {
            // Move the midpoint first, then hold the map under it while scaling.
            foreach (var (otherId, other) in Contacts)
            {
                if (otherId == id) continue;
                double oldSpan = double.Hypot(previous.X - other.X, previous.Y - other.Y);
                double newSpan = double.Hypot(x - other.X, y - other.Y);
                Map.Pan(dx / 2, dy / 2);
                if (oldSpan >= 1 && newSpan >= 1)
                    Map.Zoom(newSpan / oldSpan, (x + other.X) / 2, (y + other.Y) / 2);
            }
        }
        Contacts[id] = (x, y);
        return View();
    }

    [JSExport]
    public static bool PointerUp(int id, double x, double y) =>
        Contacts.Remove(id, out var last) && !pinched && travel + double.Hypot(x - last.X, y - last.Y) <= TapSlop;

    [JSExport]
    public static void CancelPointer(int id) => Contacts.Remove(id);
}

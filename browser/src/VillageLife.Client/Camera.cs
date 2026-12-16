namespace VillageLife.Client;

internal sealed class Camera
{
    private double left, top, right, bottom;

    public double X { get; private set; }
    public double Y { get; private set; }
    public double Scale { get; private set; } = 1;

    public void Bounds(double left, double top, double right, double bottom)
    {
        if (!double.IsFinite(right - left) || !double.IsFinite(bottom - top) || right <= left || bottom <= top)
            throw new ArgumentException("Map bounds must enclose a finite area.");
        (this.left, this.top, this.right, this.bottom) = (left, top, right, bottom);
        Center(X, Y);
    }

    private void Center(double x, double y)
    {
        if (!double.IsFinite(x) || !double.IsFinite(y))
            throw new ArgumentException("The camera needs finite coordinates.");
        X = Math.Clamp(x, left, right);
        Y = Math.Clamp(y, top, bottom);
    }

    public void Reset(double x, double y, double viewportWidth)
    {
        if (!double.IsFinite(viewportWidth) || viewportWidth <= 0)
            throw new ArgumentOutOfRangeException(nameof(viewportWidth));
        Center(x, y);
        Scale = Math.Clamp(viewportWidth / 2900, .22, 1);
    }

    public void Fit(double width, double height)
    {
        if (!double.IsFinite(width) || !double.IsFinite(height) || width <= 0 || height <= 0)
            throw new ArgumentException("The map needs a nonempty viewport.");
        Center(left + (right - left) / 2, top + (bottom - top) / 2);
        Scale = Math.Min(width / (right - left), height / (bottom - top));
    }

    public void Pan(double dx, double dy) => Center(X - dx / Scale, Y - dy / Scale);

    public void Zoom(double factor, double offsetX, double offsetY)
    {
        if (!double.IsFinite(factor) || factor <= 0)
            throw new ArgumentOutOfRangeException(nameof(factor));
        double next = Math.Clamp(Scale * factor, .04, 2);
        double change = 1 / Scale - 1 / next;
        Center(X + offsetX * change, Y + offsetY * change);
        Scale = next;
    }
}

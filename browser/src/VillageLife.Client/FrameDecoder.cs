using System.Buffers.Binary;
using System.Runtime.InteropServices.JavaScript;

namespace VillageLife.Client;

public static partial class Client
{
    // Return the RGBA texture followed by one picking bit per pixel in one interop call.
    [JSExport]
    public static byte[] DecodeFrame(byte[] frame, int width, int height)
    {
        if (width <= 0 || height <= 0 || (long)width * height > 2048 * 2048 || frame.Length < 2)
            throw new ArgumentException("Invalid original sprite dimensions.");

        int pixels = width * height;
        int colors = BinaryPrimitives.ReadUInt16LittleEndian(frame);
        int data = 2 + colors * 4;
        if (colors > 256 || frame.Length != data + pixels * (colors == 0 ? 4 : 2))
            throw new ArgumentException("Invalid original sprite planes.");

        int mask = pixels * 4;
        var output = new byte[mask + (pixels + 7) / 8];
        if (colors == 0)
        {
            frame.AsSpan(data).CopyTo(output);
        }
        else
        {
            for (int i = 0; i < pixels; i++)
            {
                int index = frame[data + i];
                if (index >= colors)
                    throw new ArgumentException("Original sprite uses an undeclared color.");
                int src = 2 + index * 4, dst = i * 4;
                output[dst] = frame[src];
                output[dst + 1] = frame[src + 1];
                output[dst + 2] = frame[src + 2];
                output[dst + 3] = frame[data + pixels + i];
            }
        }
        for (int i = 0; i < pixels; i++)
        {
            if (output[i * 4 + 3] >= 32)
                output[mask + (i >> 3)] |= (byte)(1 << (i & 7));
        }
        return output;
    }
}

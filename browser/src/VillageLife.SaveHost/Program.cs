using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.StaticFiles;
using Microsoft.Extensions.FileProviders;
using VillageLife.Core;

if (args is ["--check"])
{
    using var client = new HttpClient { Timeout = TimeSpan.FromSeconds(2) };
    using var reply = await client.GetAsync("http://127.0.0.1:8080/api/health");
    return reply.IsSuccessStatusCode ? 0 : 1;
}

var builder = WebApplication.CreateBuilder(args);
builder.WebHost.ConfigureKestrel(options => options.Limits.MaxRequestBodySize = VillageSaves.MaxBytes);
var app = builder.Build();
var directory = Path.GetFullPath(app.Configuration["VILLAGELIFE_SAVE_DIRECTORY"] ?? "artifacts/willowbank-saves");
if (OperatingSystem.IsWindows())
    Directory.CreateDirectory(directory);
else
    Directory.CreateDirectory(directory, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);

using var writes = new SemaphoreSlim(1);
using var bundle = app.Configuration["VILLAGELIFE_BUNDLE"] is { Length: > 0 } path
    ? new PhysicalFileProvider(Path.GetFullPath(path))
    : null;
if (bundle is not null)
{
    if (!bundle.GetFileInfo("index.html").Exists)
        throw new InvalidOperationException("VILLAGELIFE_BUNDLE must point to the browser's published wwwroot directory.");
    app.Use(async (context, next) =>
    {
        context.Response.Headers["Cross-Origin-Opener-Policy"] = "same-origin";
        context.Response.Headers["Cross-Origin-Embedder-Policy"] = "require-corp";
        context.Response.Headers["X-Content-Type-Options"] = "nosniff";
        await next(context);
    });
    app.UseDefaultFiles(new DefaultFilesOptions { FileProvider = bundle });
    var contentTypes = new FileExtensionContentTypeProvider();
    contentTypes.Mappings[".wasm"] = "application/wasm";
    contentTypes.Mappings[".dat"] = "application/octet-stream";
    contentTypes.Mappings[".symbols"] = "text/plain";
    app.UseStaticFiles(new StaticFileOptions { FileProvider = bundle, ContentTypeProvider = contentTypes });
}

MapSaveEndpoints();
await app.RunAsync();
return 0;

void MapSaveEndpoints()
{
    app.MapGet("/api/health", () => Results.Ok(new { service = "willowbank-saves" }));
    app.MapGet("/api/save", async (HttpContext context) =>
    {
        context.Response.Headers.CacheControl = "no-store";
        var file = SavePath(context.Request);
        if (file is null)
            return Results.Unauthorized();
        var existing = await ReadExisting(file, context.RequestAborted);
        if (existing is null)
            return Results.NotFound();
        context.Response.Headers.ETag = Tag(VillageSaves.Read(existing).Revision);
        return Results.Content(existing, "application/json");
    });

    app.MapPut("/api/save", async (HttpContext context) =>
    {
        context.Response.Headers.CacheControl = "no-store";
        var file = SavePath(context.Request);
        if (file is null)
            return Results.Unauthorized();
        if (!context.Request.HasJsonContentType())
            return Results.StatusCode(StatusCodes.Status415UnsupportedMediaType);

        var cancellation = context.RequestAborted;
        VillageSave incoming;
        try
        {
            using var reader = new StreamReader(context.Request.Body, new UTF8Encoding(false, true));
            incoming = VillageSaves.Read(await reader.ReadToEndAsync(cancellation));
        }
        catch (Exception error) when (error is JsonException or InvalidDataException or DecoderFallbackException)
        {
            return Results.BadRequest(new { error = "Invalid Willowbank checkpoint." });
        }

        var json = VillageSaves.Write(incoming);
        await writes.WaitAsync(cancellation);
        try
        {
            var existing = await ReadExisting(file, cancellation);
            if (existing is not null)
            {
                if (existing == json)
                    return Results.NoContent();
                var current = VillageSaves.Read(existing).Revision;
                if (context.Request.Headers.IfMatch != Tag(current) || current >= incoming.Revision)
                    return Conflict();
            }
            else if (context.Request.Headers.IfNoneMatch != "*")
                return Conflict();

            var temp = file + ".next";
            try
            {
                await File.WriteAllTextAsync(temp, json, cancellation);
                File.Move(temp, file, overwrite: true);
            }
            finally
            {
                File.Delete(temp);
            }
            return Results.NoContent();
        }
        finally
        {
            writes.Release();
        }
    });
}

static string Tag(long revision) => $"\"{revision}\"";
static IResult Conflict() => Results.Conflict(new { error = "The server checkpoint has changed." });

string? SavePath(HttpRequest request)
{
    var value = request.Headers.Authorization.ToString();
    const string bearer = "Bearer ";
    if (!value.StartsWith(bearer, StringComparison.Ordinal) || value.Length != bearer.Length + 64)
        return null;
    var token = value[bearer.Length..];
    if (token.Any(character => character is not (>= '0' and <= '9' or >= 'a' and <= 'f')))
        return null;
    return Path.Combine(directory, Convert.ToHexStringLower(SHA256.HashData(Encoding.ASCII.GetBytes(token))) + ".json");
}

static async Task<string?> ReadExisting(string file, CancellationToken cancellation)
{
    try
    {
        using var reader = new StreamReader(new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete));
        return await reader.ReadToEndAsync(cancellation);
    }
    catch (FileNotFoundException)
    {
        return null;
    }
}

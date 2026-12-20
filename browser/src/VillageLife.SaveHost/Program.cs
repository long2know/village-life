using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.StaticFiles;
using Microsoft.Extensions.FileProviders;
using VillageLife.Core;
using VillageLife.SaveHost;

var mount = MountPath(Environment.GetEnvironmentVariable("BASE_URL"));
if (args is ["--check"])
{
    using var client = new HttpClient { Timeout = TimeSpan.FromSeconds(2) };
    using var reply = await client.GetAsync($"http://127.0.0.1:8080{mount}/api/health");
    return reply.IsSuccessStatusCode ? 0 : 1;
}

var builder = WebApplication.CreateBuilder(args);
builder.WebHost.ConfigureKestrel(options => options.Limits.MaxRequestBodySize = VillageSaves.MaxBytes);
var app = builder.Build();
bool managed = app.Configuration.GetValue<bool>("VILLAGELIFE_MANAGED");
var directory = Path.GetFullPath(app.Configuration["VILLAGELIFE_SAVE_DIRECTORY"] ??
    (managed ? "artifacts/managed-saves" : "artifacts/willowbank-saves"));
if (OperatingSystem.IsWindows())
    Directory.CreateDirectory(directory);
else
    Directory.CreateDirectory(directory, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);

using var writes = new SemaphoreSlim(1);
using var bundle = app.Configuration["VILLAGELIFE_BUNDLE"] is { Length: > 0 } path
    ? new PhysicalFileProvider(Path.GetFullPath(path))
    : null;
if (mount.Length > 0)
{
    app.UsePathBase(mount);
    app.Use(async (context, next) =>
    {
        if (context.Request.PathBase != mount)
        {
            context.Response.StatusCode = StatusCodes.Status404NotFound;
            return;
        }
        if (!context.Request.Path.HasValue)
        {
            context.Response.Redirect($"{mount}/{context.Request.QueryString}", permanent: true, preserveMethod: true);
            return;
        }
        await next(context);
    });
}

if (bundle is not null)
{
    if (!bundle.GetFileInfo("index.html").Exists)
        throw new InvalidOperationException("VILLAGELIFE_BUNDLE must point to the published browser wwwroot.");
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

app.UseRouting();
if (managed)
    MapGameEndpoints();
else
    MapSaveEndpoints();
await app.RunAsync();
return 0;

static string MountPath(string? value)
{
    if (value is null or "/") return "";
    if (!Regex.IsMatch(value, @"\A(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+/?\z") || value.Contains(".."))
        throw new ArgumentException("BASE_URL must be an absolute path such as /village-life or /.");
    return value.TrimEnd('/');
}

void MapGameEndpoints()
{
    var database = new VillageDatabase(directory);
    app.MapGet("/api/health", () => Results.Ok(new { service = "village-life-managed" }));
    app.MapGet("/healthz", () => Results.Ok(new { status = "ok" }));
    app.MapPost("/api/game/open", (HttpContext context) =>
    {
        context.Response.Headers.CacheControl = "no-store";
        var player = PlayerId(context.Request);
        if (player is null) return Results.Unauthorized();
        var now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        var save = database.GetOrCreate(player, () => Village.NewOpening(now).Save());
        return Results.Ok(new { save, now });
    });
    app.MapPost("/api/game/turn", (HttpContext context, GameCommand command) =>
    {
        context.Response.Headers.CacheControl = "no-store";
        var player = PlayerId(context.Request);
        if (player is null) return Results.Unauthorized();
        if (command.Revision is null or < 0 || command.Verb is not { Length: > 0 and <= 24 } ||
            command.Site is null or { Length: > 32 } || command.Resident is null or { Length: > 32 } ||
            command.Value is null or { Length: > 100 })
            return Results.BadRequest(new { error = "Invalid village command." });

        var current = database.Read(player);
        if (current is null) return Results.NotFound();
        var village = Village.Open(current);
        var now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        if (village.Revision == command.Revision)
        {
            var turn = village.Act(command.Verb, command.Site, command.Resident, command.Value, now);
            if (!turn.Changed)
                return Results.UnprocessableEntity(new { save = current, now, turn.Message });
            var save = village.Save();
            if (database.TryUpdate(player, command.Revision.Value, save))
                return Results.Ok(new { save, now, turn.Message });
        }

        return Results.Conflict(new
        {
            save = database.Read(player),
            now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
            message = "Another tab changed the village. The latest progress is shown.",
        });
    });
}

void MapSaveEndpoints()
{
    app.MapGet("/api/health", () => Results.Ok(new { service = "willowbank-saves" }));
    app.MapGet("/api/save", async (HttpContext context) =>
    {
        context.Response.Headers.CacheControl = "no-store";
        var player = PlayerId(context.Request);
        if (player is null)
            return Results.Unauthorized();
        var file = Path.Combine(directory, player + ".json");
        var existing = await ReadExisting(file, context.RequestAborted);
        if (existing is null)
            return Results.NotFound();
        context.Response.Headers.ETag = Tag(VillageSaves.Read(existing).Revision);
        return Results.Content(existing, "application/json");
    });

    app.MapPut("/api/save", async (HttpContext context) =>
    {
        context.Response.Headers.CacheControl = "no-store";
        var player = PlayerId(context.Request);
        if (player is null)
            return Results.Unauthorized();
        var file = Path.Combine(directory, player + ".json");
        if (!context.Request.HasJsonContentType())
            return Results.StatusCode(StatusCodes.Status415UnsupportedMediaType);

        var cancellation = context.RequestAborted;
        VillageSave incoming;
        try
        {
            using var reader = new StreamReader(context.Request.Body, new UTF8Encoding(false, true));
            incoming = VillageSaves.Read(await reader.ReadToEndAsync(cancellation));
            if (incoming.Version != 1)
                return Results.BadRequest(new { error = "Expected a classic Willowbank checkpoint." });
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

static string? PlayerId(HttpRequest request)
{
    var value = request.Headers.Authorization.ToString();
    const string bearer = "Bearer ";
    if (!value.StartsWith(bearer, StringComparison.Ordinal) || value.Length != bearer.Length + 64)
        return null;
    var token = value[bearer.Length..];
    if (token.Any(character => character is not (>= '0' and <= '9' or >= 'a' and <= 'f')))
        return null;
    return Convert.ToHexStringLower(SHA256.HashData(Encoding.ASCII.GetBytes(token)));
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

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
internal sealed record GameCommand(long? Revision, string Verb, string Site, string Resident, string Value);

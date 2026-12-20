using Microsoft.Data.Sqlite;

namespace VillageLife.SaveHost;

internal sealed class VillageDatabase
{
    private readonly string connectionString;

    public VillageDatabase(string directory)
    {
        connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(directory, "village-life.sqlite3"),
            DefaultTimeout = 5,
        }.ToString();
        using var connection = Connect();
        using var command = connection.CreateCommand();
        command.CommandText = """
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS villages (
                player TEXT PRIMARY KEY,
                revision INTEGER NOT NULL,
                checkpoint TEXT NOT NULL CHECK (json_extract(checkpoint, '$.revision') IS revision)
            ) STRICT;
            """;
        command.ExecuteNonQuery();
    }

    private SqliteConnection Connect()
    {
        var connection = new SqliteConnection(connectionString);
        connection.Open();
        return connection;
    }

    public string? Read(string player)
    {
        using var connection = Connect();
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT checkpoint FROM villages WHERE player = $player";
        command.Parameters.AddWithValue("$player", player);
        return (string?)command.ExecuteScalar();
    }

    public string GetOrCreate(string player, Func<string> create)
    {
        var checkpoint = Read(player);
        if (checkpoint is not null) return checkpoint;

        using var connection = Connect();
        using var command = connection.CreateCommand();
        command.CommandText = """
            INSERT INTO villages(player, revision, checkpoint) VALUES ($player, 0, $checkpoint)
            ON CONFLICT(player) DO NOTHING
            """;
        var initial = create();
        command.Parameters.AddWithValue("$player", player);
        command.Parameters.AddWithValue("$checkpoint", initial);
        if (command.ExecuteNonQuery() == 1) return initial;
        return Read(player) ?? throw new InvalidDataException("The village disappeared during creation.");
    }

    public bool TryUpdate(string player, long expectedRevision, string checkpoint)
    {
        using var connection = Connect();
        using var command = connection.CreateCommand();
        command.CommandText = """
            UPDATE villages SET revision = revision + 1, checkpoint = $checkpoint
            WHERE player = $player AND revision = $revision
            """;
        command.Parameters.AddWithValue("$player", player);
        command.Parameters.AddWithValue("$checkpoint", checkpoint);
        command.Parameters.AddWithValue("$revision", expectedRevision);
        return command.ExecuteNonQuery() == 1;
    }
}

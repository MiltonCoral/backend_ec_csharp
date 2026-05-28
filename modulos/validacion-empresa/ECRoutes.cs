using System.Text.Json.Nodes;
using System.Threading.RateLimiting;

public static class EcService
{
    // HttpClient reutilizable (evita agotamiento de sockets/puertos)
    private static readonly HttpClient SriClient = new HttpClient(new SocketsHttpHandler
    {
        PooledConnectionLifetime = TimeSpan.FromMinutes(5)
    })
    {
        Timeout = TimeSpan.FromSeconds(5)
    };

    public static void MapValidacionEcRoutes(this WebApplication app)
    {
        app.MapGet("/api/auth/validate-ruc", async (string value, string country = "EC") =>
        {
            // Solo Ecuador soportado
            if (!string.Equals(country, "EC", StringComparison.OrdinalIgnoreCase))
            {
                return Results.Ok(new
                {
                    valid = false,
                    error = "País no soportado para validación online."
                });
            }

            var resultado = await VerificarRuc(value);

            // SRI caído o inaccesible
            if (resultado.TryGetValue("sri_caido", out var sriCaido) &&
                sriCaido is bool sriUnavailable &&
                sriUnavailable)
            {
                return Results.Ok(new
                {
                    valid = false,
                    error = resultado["error"],
                    sri_unavailable = true
                });
            }

            // RUC inválido
            if (resultado.TryGetValue("valido", out var valido) &&
                valido is bool isValid &&
                !isValid)
            {
                return Results.Ok(new
                {
                    valid = false,
                    error = resultado["error"]
                });
            }

            // RUC válido
            return Results.Ok(new
            {
                valid = true,
                razon_social = resultado["razon_social"]
            });
        })
        .RequireRateLimiting("validate_ruc");
    }

    internal static async Task<Dictionary<string, object>> VerificarRuc(string ruc)
    {
        if (string.IsNullOrWhiteSpace(ruc))
        {
            return new Dictionary<string, object>
            {
                { "valido", false },
                { "sri_caido", false },
                { "error", "RUC vacío" }
            };
        }

        var url =
            $"https://srienlinea.sri.gob.ec/sri-catastro-sujeto-servicio-internet/rest/ConsolidadoContribuyente/obtenerPorNumerosRuc?&ruc={Uri.EscapeDataString(ruc)}";

        try
        {
            using var response = await SriClient.GetAsync(url);

            if (!response.IsSuccessStatusCode)
            {
                return new Dictionary<string, object>
                {
                    { "valido", false },
                    { "sri_caido", true },
                    { "error", $"SRI no responde ({(int)response.StatusCode})" }
                };
            }

            var content = await response.Content.ReadAsStringAsync();

            if (string.IsNullOrWhiteSpace(content))
            {
                return new Dictionary<string, object>
                {
                    { "valido", false },
                    { "sri_caido", true },
                    { "error", "Respuesta vacía del SRI" }
                };
            }

            var jsonArray = JsonNode.Parse(content)?.AsArray();

            if (jsonArray is not null && jsonArray.Count > 0)
            {
                var contribuyente = jsonArray[0];

                var estado = contribuyente?["estadoContribuyenteRuc"]
                    ?.ToString()
                    .Trim()
                    .ToUpperInvariant() ?? string.Empty;

                var razonSocial = contribuyente?["razonSocial"]
                    ?.ToString()
                    .Trim() ?? string.Empty;

                if (estado == "ACTIVO")
                {
                    return new Dictionary<string, object>
                    {
                        { "valido", true },
                        { "sri_caido", false },
                        { "razon_social", razonSocial }
                    };
                }

                return new Dictionary<string, object>
                {
                    { "valido", false },
                    { "sri_caido", false },
                    { "error", $"RUC en estado: {estado}" }
                };
            }

            return new Dictionary<string, object>
            {
                { "valido", false },
                { "sri_caido", false },
                { "error", "RUC no encontrado" }
            };
        }
        catch (TaskCanceledException)
        {
            return new Dictionary<string, object>
            {
                { "valido", false },
                { "sri_caido", true },
                { "error", "Timeout de conexión con el SRI" }
            };
        }
        catch (HttpRequestException)
        {
            return new Dictionary<string, object>
            {
                { "valido", false },
                { "sri_caido", true },
                { "error", "Error de conexión con el SRI" }
            };
        }
        catch (Exception ex)
        {
            return new Dictionary<string, object>
            {
                { "valido", false },
                { "sri_caido", true },
                { "error", $"Error interno: {ex.Message}" }
            };
        }
    }
}
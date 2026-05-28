using System.Text.Json.Nodes;

public static class EcService
{
    public static void MapValidacionEcRoutes(this WebApplication app)
    {
        app.MapGet("/api/auth/validate-company-code/", async (string value) =>
        {
            var resultado = await VerificarRuc(value);

            if (resultado.ContainsKey("sri_caido") && (bool)resultado["sri_caido"]!)
                return Results.Ok(new { valid = false, error = resultado["error"], sri_unavailable = true });

            if (!(bool)resultado["valido"]!)
                return Results.Ok(new { valid = false, error = resultado["error"] });

            return Results.Ok(new { valid = true, razon_social = resultado["razon_social"] });
        });
    }

    internal static async Task<Dictionary<string, object>> VerificarRuc(string ruc)
    {
        var url = $"https://srienlinea.sri.gob.ec/sri-catastro-sujeto-servicio-internet/rest/ConsolidadoContribuyente/obtenerPorNumerosRuc?&ruc={ruc}";
        using var client = new HttpClient();
        client.Timeout = TimeSpan.FromSeconds(5);

        try
        {
            var response = await client.GetAsync(url);
            if (!response.IsSuccessStatusCode)
                return new Dictionary<string, object> { { "valido", false }, { "sri_caido", true }, { "error", "SRI no responde" } };

            var content = await response.Content.ReadAsStringAsync();
            var jsonArray = JsonNode.Parse(content)?.AsArray();

            if (jsonArray != null && jsonArray.Count > 0)
            {
                var contribuyente = jsonArray[0];
                var estado = contribuyente?["estadoContribuyenteRuc"]?.ToString().ToUpper() ?? "";
                var razonSocial = contribuyente?["razonSocial"]?.ToString() ?? "";

                return estado == "ACTIVO"
                    ? new Dictionary<string, object> { { "valido", true }, { "sri_caido", false }, { "razon_social", razonSocial } }
                    : new Dictionary<string, object> { { "valido", false }, { "sri_caido", false }, { "error", $"RUC en estado: {estado}" } };
            }

            return new Dictionary<string, object> { { "valido", false }, { "sri_caido", false }, { "error", "RUC no encontrado" } };
        }
        catch (Exception)
        {
            return new Dictionary<string, object> { { "valido", false }, { "sri_caido", true }, { "error", "Timeout o error de conexión" } };
        }
    }
}
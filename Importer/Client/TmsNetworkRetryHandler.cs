using Microsoft.Extensions.Logging;

namespace Importer.Client;

/// <summary>
/// Retries TMS calls on transport failures such as connection reset and timeout.
/// </summary>
internal sealed class TmsNetworkRetryHandler : DelegatingHandler
{
    internal const int MaxAttempts = 15;
    internal static int[] BackoffMs =
    {
        1000, 2000, 4000, 4000, 4000, 4000, 4000,
        4000, 4000, 4000, 4000, 4000, 4000, 4000
    };

    private readonly ILogger<TmsNetworkRetryHandler>? _logger;

    public TmsNetworkRetryHandler(ILogger<TmsNetworkRetryHandler>? logger = null)
    {
        _logger = logger;
    }

    internal TmsNetworkRetryHandler(HttpMessageHandler inner, ILogger<TmsNetworkRetryHandler>? logger = null)
        : base(inner)
    {
        _logger = logger;
    }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        var body = request.Content == null
            ? null
            : await request.Content.ReadAsByteArrayAsync(cancellationToken).ConfigureAwait(false);

        for (var attempt = 1; ; attempt++)
        {
            using var clone = Clone(request, body);
            try
            {
                var response = await base.SendAsync(clone, cancellationToken).ConfigureAwait(false);
                await BufferAsync(response, cancellationToken).ConfigureAwait(false);
                return response;
            }
            catch (Exception ex) when (IsTransient(ex) && attempt < MaxAttempts && !cancellationToken.IsCancellationRequested)
            {
                var delay = BackoffMs[attempt - 1];
                _logger?.LogWarning(ex, "TMS {Method} {Uri} failed (attempt {Attempt}/{Max}): {Message}; retry in {Delay}ms",
                    request.Method, request.RequestUri, attempt, MaxAttempts, ex.Message, delay);
                await Task.Delay(delay, cancellationToken).ConfigureAwait(false);
            }
        }
    }

    internal static bool IsTransient(Exception ex)
    {
        for (var current = ex; current != null; current = current.InnerException)
        {
            if (current is HttpRequestException or IOException or TimeoutException)
                return true;
            if (current is TaskCanceledException)
                return true;
        }

        return false;
    }

    private static async Task BufferAsync(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        if (response.Content == null)
            return;

        var bytes = await response.Content.ReadAsByteArrayAsync(cancellationToken).ConfigureAwait(false);
        var buffered = new ByteArrayContent(bytes);
        foreach (var header in response.Content.Headers)
            buffered.Headers.TryAddWithoutValidation(header.Key, header.Value);
        response.Content.Dispose();
        response.Content = buffered;
    }

    private static HttpRequestMessage Clone(HttpRequestMessage request, byte[]? body)
    {
        var clone = new HttpRequestMessage(request.Method, request.RequestUri)
        {
            Version = request.Version
        };
        foreach (var header in request.Headers)
            clone.Headers.TryAddWithoutValidation(header.Key, header.Value);
        if (body == null)
            return clone;

        clone.Content = new ByteArrayContent(body);
        if (request.Content == null)
            return clone;
        foreach (var header in request.Content.Headers)
            clone.Content.Headers.TryAddWithoutValidation(header.Key, header.Value);
        return clone;
    }
}

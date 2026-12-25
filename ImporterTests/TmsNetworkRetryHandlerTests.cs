using System.Net;
using Importer.Client;

namespace ImporterTests;

[TestFixture]
public class TmsNetworkRetryHandlerTests
{
    [SetUp]
    public void ZeroBackoff()
    {
        for (var i = 0; i < TmsNetworkRetryHandler.BackoffMs.Length; i++)
            TmsNetworkRetryHandler.BackoffMs[i] = 0;
    }

    [Test]
    public async Task SendAsync_RetriesTransportFailureThenSucceeds()
    {
        var inner = new FlakyHandler(failures: 2);
        using var client = new HttpClient(new TmsNetworkRetryHandler(inner));

        var response = await client.GetAsync("https://tms.example/adapters/health");

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(inner.Calls, Is.EqualTo(3));
    }

    [Test]
    public async Task SendAsync_DoesNotRetryHttpErrorResponse()
    {
        var inner = new FlakyHandler(failures: 0, status: HttpStatusCode.BadRequest);
        using var client = new HttpClient(new TmsNetworkRetryHandler(inner));

        var response = await client.GetAsync("https://tms.example/adapters/health");

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(inner.Calls, Is.EqualTo(1));
    }

    private sealed class FlakyHandler : HttpMessageHandler
    {
        private readonly int _failures;
        private readonly HttpStatusCode _status;
        public int Calls { get; private set; }

        public FlakyHandler(int failures, HttpStatusCode status = HttpStatusCode.OK)
        {
            _failures = failures;
            _status = status;
        }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Calls++;
            if (Calls <= _failures)
                throw new HttpRequestException("connection reset", new IOException("Connection reset"));

            return Task.FromResult(new HttpResponseMessage(_status)
            {
                Content = new StringContent("ok")
            });
        }
    }
}

package io.github.musika.mobile.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncProtocolTest {

    @Test
    fun `hmac key is sha256 of the secret`() {
        assertEquals(
            "1ec1c26b50d5d3c58d9583181af8076655fe00756bf7285940ba3670f99fcba0",
            SyncApi.hmacKey("s3cret"),
        )
    }

    @Test
    fun `signature matches the pinned protocol vector`() {
        // docs/sync-protocol.md §4.1: must never change without musika-sync/2.
        assertEquals(
            "71d4b314263f67d724832472368a7c65215e1cc16fe73c0e61963e7bfbd82b45",
            SyncApi.sign(
                key = SyncApi.hmacKey("s3cret"),
                method = "GET",
                path = "/v1/ping",
                body = ByteArray(0),
                timestamp = 1760000000,
                nonce = "0123456789abcdef0123456789abcdef",
            ),
        )
    }

    @Test
    fun `empty body hash is the known sha256`() {
        assertEquals(
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            SyncApi.sha256Hex(ByteArray(0)),
        )
    }

    @Test
    fun `nonces are unique 32 character hex strings`() {
        val nonces = List(50) { SyncApi.newNonce() }
        assertEquals(50, nonces.toSet().size)
        assertTrue(nonces.all { it.length == 32 && it.all { c -> c in "0123456789abcdef" } })
    }

    @Test
    fun `pair uri parses in any parameter order`() {
        val payload = Pairing.parseUri(
            "musika://pair?name=Studio%20Mac&code=abcd-efgh&url=http%3A%2F%2F192.168.1.20%3A8731&v=1",
        )
        assertEquals(
            PairPayload(
                serverUrl = "http://192.168.1.20:8731",
                code = "ABCD-EFGH",
                serverName = "Studio Mac",
            ),
            payload,
        )
    }

    @Test
    fun `pair uri rejects wrong scheme, missing fields and bad codes`() {
        assertNull(Pairing.parseUri("https://example.com/pair?url=http://x&code=ABCD-EFGH"))
        assertNull(Pairing.parseUri("musika://pair?code=ABCD-EFGH"))
        assertNull(Pairing.parseUri("musika://pair?url=http%3A%2F%2F192.168.1.2%3A1&code=ABCD-EFG0"))
        assertNull(Pairing.parseUri(""))
    }

    @Test
    fun `pair codes are normalised and validated`() {
        assertEquals("ABCD-EFGH", Pairing.normalizeCode("abcd efgh"))
        assertEquals("ABCD-EFGH", Pairing.normalizeCode("ABCD-EFGH"))
        assertNull(Pairing.normalizeCode("ABCD-EFG"))
        assertNull(Pairing.normalizeCode("ABCD-EFG0")) // 0 is not in the alphabet
    }

    @Test
    fun `server urls accept host and port with or without a scheme`() {
        assertEquals("http://192.168.1.20:8731", Pairing.normalizeServerUrl("192.168.1.20:8731"))
        assertEquals(
            "http://192.168.1.20:8731",
            Pairing.normalizeServerUrl("http://192.168.1.20:8731/"),
        )
        assertNull(Pairing.normalizeServerUrl(""))
        assertNull(Pairing.normalizeServerUrl("not a url"))
    }

    @Test
    fun `plain http is limited to local network addresses`() {
        assertTrue(SyncApi.isAcceptableUrl("http://192.168.1.20:8731"))
        assertTrue(SyncApi.isAcceptableUrl("http://10.0.0.5:8731"))
        assertTrue(SyncApi.isAcceptableUrl("http://172.16.3.4:8731"))
        assertTrue(SyncApi.isAcceptableUrl("http://localhost:8731"))
        assertTrue(SyncApi.isAcceptableUrl("https://sync.example.com"))
        assertFalse(SyncApi.isAcceptableUrl("http://8.8.8.8:8731"))
        assertFalse(SyncApi.isAcceptableUrl("ftp://192.168.1.2"))
        assertFalse(SyncApi.isAcceptableUrl("nonsense"))
    }

    @Test
    fun `byte formatting is human readable`() {
        assertEquals("512 B", formatBytes(512))
        assertEquals("1.5 KB", formatBytes(1536))
        assertEquals("2.0 MB", formatBytes(2L * 1024 * 1024))
    }

    @Test
    fun `loopback fallback keeps the port for the usb tunnel`() {
        assertEquals(
            "http://127.0.0.1:8731",
            SyncApi.loopbackUrl("http://192.168.1.20:8731"),
        )
        assertEquals(
            "http://127.0.0.1:8731",
            SyncApi.loopbackUrl("http://192.168.1.20:8731/"),
        )
        assertEquals(
            "http://127.0.0.1:9000",
            SyncApi.loopbackUrl("http://musika.local:9000"),
        )
    }

    @Test
    fun `an address already on loopback has no fallback`() {
        assertNull(SyncApi.loopbackUrl("http://127.0.0.1:8731"))
        assertNull(SyncApi.loopbackUrl("http://localhost:8731"))
        assertNull(SyncApi.loopbackUrl("not a url"))
    }
}

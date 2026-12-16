package ru.smartstudent.app

import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.URI
import java.util.Collections
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

data class DiscoveredServer(val name: String, val url: String)

fun privateServerAddress(url: String): Boolean = runCatching {
    val uri = URI(url)
    val parts = (uri.host ?: "").split('.').map { it.toIntOrNull() ?: -1 }
    parts.size == 4 && parts.all { it in 0..255 } && uri.userInfo == null &&
        (parts[0] == 10 || parts[0] == 127 || (parts[0] == 192 && parts[1] == 168) ||
            (parts[0] == 172 && parts[1] in 16..31) || (parts[0] == 100 && parts[1] in 64..127))
}.getOrDefault(false)

object ServerDiscovery {
    suspend fun scan(knownServer: String? = null): List<DiscoveredServer> = withContext(Dispatchers.IO) {
        val found = ConcurrentHashMap<String, DiscoveredServer>()
        val interfaces = Collections.list(NetworkInterface.getNetworkInterfaces()).filter { it.isUp && !it.isLoopback }
        val addresses = interfaces.flatMap { it.interfaceAddresses }.filter { it.address is Inet4Address }
        // Broadcast finds the actual subnet; point-to-point VPNs may need a direct IP instead.
        DatagramSocket().use { socket ->
            socket.broadcast = true; socket.soTimeout = 300
            val message = "SMARTSTUDENT_DISCOVER_V1".toByteArray()
            val direct = knownServer?.takeIf { privateServerAddress(it) }?.let { InetAddress.getByName(URI(it).host) }
            val targets = addresses.mapNotNull { it.broadcast } + listOfNotNull(direct, InetAddress.getByName("255.255.255.255"))
            targets.distinct().forEach { target ->
                runCatching { socket.send(DatagramPacket(message, message.size, target, 8001)) }
            }
            val until = System.nanoTime() + 2_000_000_000
            while (System.nanoTime() < until) {
                ensureActive()
                runCatching {
                    val packet = DatagramPacket(ByteArray(2048), 2048)
                    socket.receive(packet)
                    val info = JSONObject(String(packet.data, 0, packet.length))
                    if (info.optString("service") == "smartstudent" && info.optInt("protocol") == 1 && info.optInt("port") == 8000) {
                        val url = "http://${packet.address.hostAddress}:8000"
                        if (privateServerAddress(url)) found[url] = DiscoveredServer(info.optString("name", "ПК"), url)
                    }
                }
            }
        }
        // Bounded fallback when Wi-Fi/VPN blocks broadcasts: at most two adjacent /24 ranges.
        if (found.isEmpty()) {
            val subnets = addresses.mapNotNull { address ->
                val ip = address.address.hostAddress ?: return@mapNotNull null
                if (privateServerAddress("http://$ip") && !ip.startsWith("100.")) ip.substringBeforeLast('.') else null
            }.distinct().take(2)
            val client = OkHttpClient.Builder().connectTimeout(300, TimeUnit.MILLISECONDS)
                .readTimeout(300, TimeUnit.MILLISECONDS).callTimeout(500, TimeUnit.MILLISECONDS)
                .followRedirects(false).build()
            try {
                withTimeoutOrNull(8000) {
                    val slots = Semaphore(24)
                    coroutineScope {
                        subnets.flatMap { subnet -> (1..254).map { host -> async {
                            slots.withPermit {
                                ensureActive()
                                val url = "http://$subnet.$host:8000"
                                runCatching {
                                    client.newCall(Request.Builder().url("$url/discovery").build()).execute().use { response ->
                                        val source = response.body?.source()
                                        source?.request(1024)
                                        val body = source?.buffer?.readUtf8(minOf(1024L, source.buffer.size))
                                        if (response.isSuccessful && body != null) {
                                            val info = JSONObject(body)
                                            if (info.optString("service") == "smartstudent" && info.optInt("protocol") == 1) found[url] = DiscoveredServer(info.optString("name", "ПК"), url)
                                        }
                                    }
                                }
                            }
                        } } }.awaitAll()
                    }
                }
            } finally { client.connectionPool.evictAll(); client.dispatcher.executorService.shutdown() }
        }
        found.values.sortedBy { it.url }
    }
}

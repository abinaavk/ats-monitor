package com.abinaavk.atsmonitor.core

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

data class HttpRequest(
    val method: String,
    val url: String,
    val headers: Map<String, String> = emptyMap(),
    val body: String? = null,
)

data class HttpReply(val status: Int, val body: String, val headers: Map<String, String> = emptyMap())

fun interface HttpTransport {
    @Throws(IOException::class)
    fun send(request: HttpRequest): HttpReply
}

/** java.net only, so the core runs on a plain JVM in tests. Redirects are never followed; certificates always checked. */
class UrlConnectionTransport(private val timeoutMillis: Int = 20_000) : HttpTransport {
    override fun send(request: HttpRequest): HttpReply {
        val connection = URL(request.url).openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = timeoutMillis
            connection.readTimeout = timeoutMillis
            connection.requestMethod = request.method
            connection.useCaches = false
            request.headers.forEach { (k, v) -> connection.setRequestProperty(k, v) }
            if (request.body != null) {
                connection.doOutput = true
                val bytes = request.body.toByteArray(Charsets.UTF_8)
                connection.setFixedLengthStreamingMode(bytes.size)
                connection.outputStream.use { it.write(bytes) }
            }
            val status = connection.responseCode
            val stream = if (status >= 400) connection.errorStream else connection.inputStream
            val text = stream?.use { input ->
                val buffer = input.readNBytes(MAX_REPLY + 1)
                if (buffer.size > MAX_REPLY) throw IOException("reply too large")
                String(buffer, Charsets.UTF_8)
            } ?: ""
            return HttpReply(status, text)
        } finally {
            connection.disconnect()
        }
    }

    companion object {
        const val MAX_REPLY = 8 * 1024 * 1024
    }
}

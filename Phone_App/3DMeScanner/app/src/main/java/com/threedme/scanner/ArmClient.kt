package com.threedme.scanner

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.Closeable
import java.io.IOException
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.InetSocketAddress
import java.net.Socket

/**
 * TCP link to the arm firmware (port 23). One command per line; every reply is a
 * single line starting with "OK" or "ERR". See PROTOCOL.md.
 */
class ArmClient(private val host: String, private val port: Int) : Closeable {
    private var socket: Socket? = null
    private var reader: BufferedReader? = null
    private var writer: BufferedWriter? = null
    private val lock = Mutex()

    class ArmError(val reply: String) : Exception(reply)

    private fun open() {
        close()
        val s = Socket()
        s.connect(InetSocketAddress(host, port), 4000)
        s.tcpNoDelay = true
        s.soTimeout = 5000
        socket = s
        reader = BufferedReader(InputStreamReader(s.getInputStream(), Charsets.US_ASCII))
        writer = BufferedWriter(OutputStreamWriter(s.getOutputStream(), Charsets.US_ASCII))
        reader!!.readLine() // banner: "OK 3D-Me arm fw=..."
    }

    /** Send one command and return the reply line. Reconnects once if the link dropped. */
    suspend fun cmd(line: String, timeoutMs: Int = 5000): String = lock.withLock {
        withContext(Dispatchers.IO) {
            try {
                exchange(line, timeoutMs)
            } catch (e: java.net.SocketTimeoutException) {
                close()          // a late reply would desync the stream; start fresh next time
                throw e
            } catch (e: IOException) {
                open()
                exchange(line, timeoutMs)
            }
        }
    }

    private fun exchange(line: String, timeoutMs: Int): String {
        if (socket?.isConnected != true || socket?.isClosed == true) open()
        socket!!.soTimeout = timeoutMs
        writer!!.write(line)
        writer!!.write("\n")
        writer!!.flush()
        while (true) {
            val r = reader!!.readLine() ?: throw IOException("arm closed the connection")
            if (r.startsWith("OK") || r.startsWith("ERR")) return r
        }
    }

    /** Like [cmd] but throws [ArmError] on an ERR reply. */
    suspend fun ok(line: String, timeoutMs: Int = 5000): String {
        val r = cmd(line, timeoutMs)
        if (r.startsWith("ERR")) throw ArmError("$line -> $r")
        return r
    }

    suspend fun status(): Map<String, String> = kv(ok("STATUS"))

    /** Move and block until the arm reports it has stopped. Returns (az, pol) as reported. */
    suspend fun moveAndWait(moveCommand: String, timeoutMs: Int = 90_000): Pair<Double, Double> {
        ok(moveCommand)
        val pos = kv(ok("WAIT $timeoutMs", timeoutMs + 5000))
        return pos.getValue("az").toDouble() to pos.getValue("pol").toDouble()
    }

    override fun close() {
        try { socket?.close() } catch (_: IOException) {}
        socket = null
    }

    companion object {
        fun kv(reply: String): Map<String, String> = reply.split(' ').mapNotNull {
            val i = it.indexOf('=')
            if (i > 0) it.substring(0, i) to it.substring(i + 1) else null
        }.toMap()

        /** "host" or "host:port" -> pair (default port 23). */
        fun parse(address: String): Pair<String, Int> {
            val a = address.trim()
            val i = a.lastIndexOf(':')
            return if (i > 0) a.substring(0, i) to (a.substring(i + 1).toIntOrNull() ?: 23) else a to 23
        }
    }
}

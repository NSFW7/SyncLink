package com.synclink.android.transfers

import java.io.InputStream
import java.security.MessageDigest

object Sha256 {
    private const val HEX = "0123456789abcdef"

    fun hashStream(
        input: InputStream,
        bufferSize: Int = 64 * 1024,
        onProgress: ((bytesRead: Long) -> Unit)? = null
    ): String {
        require(bufferSize > 0)
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(bufferSize)
        var total = 0L
        while (true) {
            val read = input.read(buffer)
            if (read < 0) break
            if (read > 0) {
                digest.update(buffer, 0, read)
                total += read.toLong()
                onProgress?.invoke(total)
            }
        }
        return toHex(digest.digest())
    }

    fun toHex(bytes: ByteArray): String {
        val out = StringBuilder(bytes.size * 2)
        for (byte in bytes) {
            val value = byte.toInt() and 0xff
            out.append(HEX[value ushr 4])
            out.append(HEX[value and 0x0f])
        }
        return out.toString()
    }
}

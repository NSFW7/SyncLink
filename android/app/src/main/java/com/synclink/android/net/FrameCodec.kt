package com.synclink.android.net

import com.synclink.android.protocol.ProtocolConstants
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.charset.StandardCharsets

object FrameCodec {
    @Throws(Exception::class)
    fun readFrame(input: InputStream): ByteArray {
        val dis = if (input is DataInputStream) input else DataInputStream(input)
        val len = dis.readInt()
        if (len <= 0 || len > ProtocolConstants.MAX_FRAME_BYTES) {
            throw IllegalArgumentException("invalid frame size: $len")
        }
        val buf = ByteArray(len)
        dis.readFully(buf)
        return buf
    }

    @Throws(Exception::class)
    fun writeFrame(output: OutputStream, jsonBytes: ByteArray) {
        if (jsonBytes.size > ProtocolConstants.MAX_FRAME_BYTES) {
            throw IllegalArgumentException("frame too large: ${jsonBytes.size}")
        }
        val dos = if (output is DataOutputStream) output else DataOutputStream(output)
        dos.writeInt(jsonBytes.size)
        dos.write(jsonBytes)
        dos.flush()
    }

    fun bytesToUtf8(b: ByteArray): String = String(b, StandardCharsets.UTF_8)
    fun utf8ToBytes(s: String): ByteArray = s.toByteArray(StandardCharsets.UTF_8)
}

package com.synclink.android.crypto

import org.bouncycastle.crypto.digests.SHA256Digest
import org.bouncycastle.crypto.generators.HKDFBytesGenerator
import org.bouncycastle.crypto.macs.HMac
import org.bouncycastle.crypto.params.Ed25519PrivateKeyParameters
import org.bouncycastle.crypto.params.Ed25519PublicKeyParameters
import org.bouncycastle.crypto.params.HKDFParameters
import org.bouncycastle.crypto.params.X25519PrivateKeyParameters
import org.bouncycastle.crypto.params.X25519PublicKeyParameters
import org.bouncycastle.crypto.signers.Ed25519Signer
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

object Crypto {
    fun ed25519GenerateSeed(): ByteArray {
        val b = ByteArray(32)
        java.security.SecureRandom().nextBytes(b)
        return b
    }

    fun ed25519PublicRawFromSeed(seed: ByteArray): ByteArray {
        require(seed.size == 32) { "ed25519 seed must be 32 bytes" }
        val priv = Ed25519PrivateKeyParameters(seed, 0)
        return priv.generatePublicKey().encoded
    }

    fun ed25519Sign(seed: ByteArray, message: ByteArray): ByteArray {
        val priv = Ed25519PrivateKeyParameters(seed, 0)
        val signer = Ed25519Signer()
        signer.init(true, priv)
        signer.update(message, 0, message.size)
        return signer.generateSignature()
    }

    fun ed25519Verify(pubRaw: ByteArray, message: ByteArray, signature: ByteArray): Boolean {
        return try {
            val pub = Ed25519PublicKeyParameters(pubRaw, 0)
            val verifier = Ed25519Signer()
            verifier.init(false, pub)
            verifier.update(message, 0, message.size)
            verifier.verifySignature(signature)
        } catch (e: Exception) {
            false
        }
    }

    data class X25519Ephemeral(val private: X25519PrivateKeyParameters, val publicRaw: ByteArray) {
        val publicB64: String get() = Base64Url.encode(publicRaw)
    }

    fun x25519GenerateEphemeral(): X25519Ephemeral {
        val rnd = java.security.SecureRandom()
        val priv = X25519PrivateKeyParameters(rnd)
        val pub = priv.generatePublicKey().encoded
        return X25519Ephemeral(priv, pub)
    }

    fun x25519SharedRaw(private: X25519PrivateKeyParameters, peerPublicRaw: ByteArray): ByteArray {
        val peer = X25519PublicKeyParameters(peerPublicRaw, 0)
        val shared = ByteArray(32)
        private.generateSecret(peer, shared, 0)
        return shared
    }

    fun pairingMac(code: String, challenge: ByteArray, clientShare: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(code.toByteArray(StandardCharsets.UTF_8), "HmacSHA256"))
        mac.update(challenge)
        mac.update(clientShare.toByteArray(StandardCharsets.UTF_8))
        return Base64Url.encode(mac.doFinal())
    }

    fun verifyPairingMac(code: String, challenge: ByteArray, clientShare: String, presented: String): Boolean {
        val expected = pairingMac(code, challenge, clientShare)
        return try {
            MessageDigest.isEqual(Base64Url.decode(expected), Base64Url.decode(presented))
        } catch (_: Exception) {
            false
        }
    }

    fun hkdfSha256SessionKey(localShareB64: String, peerShareB64: String, sharedSecret: ByteArray): ByteArray {
        val pairs = listOf(localShareB64.trimEnd('='), peerShareB64.trimEnd('=')).sorted()
        val saltInput = (pairs[0] + "|" + pairs[1]).toByteArray(StandardCharsets.US_ASCII)
        val salt = MessageDigest.getInstance("SHA-256").digest(saltInput)
        val hkdf = HKDFBytesGenerator(SHA256Digest())
        hkdf.init(HKDFParameters(sharedSecret, salt, "synclink-v1-session".toByteArray(StandardCharsets.UTF_8)))
        val okm = ByteArray(32)
        hkdf.generateBytes(okm, 0, 32)
        return okm
    }

    fun aesGcmSeal(key: ByteArray, seq: Long, plaintext: ByteArray): Pair<ByteArray, ByteArray> {
        val nonce = ByteArray(12)
        var v = seq
        for (i in 11 downTo 0) {
            nonce[i] = (v and 0xFF).toByte()
            v = v shr 8
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        val spec = GCMParameterSpec(128, nonce)
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), spec)
        cipher.updateAAD("synclink:$seq".toByteArray(StandardCharsets.US_ASCII))
        val ct = cipher.doFinal(plaintext)
        return Pair(nonce, ct)
    }

    fun aesGcmOpen(key: ByteArray, seq: Long, nonce: ByteArray, ciphertextWithTag: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        val spec = GCMParameterSpec(128, nonce)
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), spec)
        cipher.updateAAD("synclink:$seq".toByteArray(StandardCharsets.US_ASCII))
        return cipher.doFinal(ciphertextWithTag)
    }
}

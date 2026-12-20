package com.synclink.android.crypto

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import org.bouncycastle.crypto.params.X25519PrivateKeyParameters
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Stage 1: persistent Ed25519 identity seed encrypted at rest using an Android Keystore AES key.
 * - Private seed is never written in plaintext to disk/logs (encrypted blob in app files dir).
 * - Pairing codes are not stored here.
 */
class IdentityStore(private val context: Context) {
    private val keystoreAlias = "synclink_identity_seed_wrap_v1"
    private val seedFile = File(context.filesDir, "identity_seed.enc")
    private var seed: ByteArray? = null

    fun loadOrCreate(): ByteArray {
        seed?.let { return it }
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (!ks.containsAlias(keystoreAlias)) {
            val kg = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
            kg.init(
                KeyGenParameterSpec.Builder(
                    keystoreAlias,
                    KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
                )
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build()
            )
            kg.generateKey()
        }
        val wrapKey = ks.getKey(keystoreAlias, null) as SecretKey
        if (seedFile.exists()) {
            val blob = seedFile.readBytes()
            // format: [12 bytes iv][ciphertext+tag]
            require(blob.size > 12) { "invalid identity blob" }
            val iv = blob.copyOfRange(0, 12)
            val ct = blob.copyOfRange(12, blob.size)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, wrapKey, GCMParameterSpec(128, iv))
            seed = cipher.doFinal(ct)
        } else {
            val newSeed = Crypto.ed25519GenerateSeed()
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, wrapKey)
            val iv = cipher.iv
            val ct = cipher.doFinal(newSeed)
            val blob = ByteArray(iv.size + ct.size)
            System.arraycopy(iv, 0, blob, 0, iv.size)
            System.arraycopy(ct, 0, blob, iv.size, ct.size)
            seedFile.writeBytes(blob)
            seed = newSeed
        }
        return seed!!
    }

    fun publicKeyRaw(): ByteArray = Crypto.ed25519PublicRawFromSeed(loadOrCreate())

    fun publicKeyB64(): String = Base64Url.encode(publicKeyRaw())

    fun sign(message: ByteArray): ByteArray = Crypto.ed25519Sign(loadOrCreate(), message)
}

package com.synclink.android

import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import com.synclink.android.crypto.Base64Url
import com.synclink.android.crypto.Crypto
import org.junit.Assert.*
import org.junit.Test
import java.nio.charset.StandardCharsets

class Stage1InteropTest {
    private fun loadVectors(): Map<String, Any?> {
        val stream = javaClass.classLoader!!.getResourceAsStream("stage1_vectors.json")
            ?: error("Missing stage1_vectors.json")
        val text = stream.bufferedReader(StandardCharsets.UTF_8).readText()
        val gson = Gson()
        return gson.fromJson(text, object : TypeToken<Map<String, Any?>>() {}.type)
    }

    @Test
    fun ed25519_verify_python_signature() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val ed = v["ed25519"] as Map<String, Any?>
        val pub = Base64Url.decode(ed["pub_raw_b64"] as String)
        val msg = Base64Url.decode(ed["message_b64"] as String)
        val sig = Base64Url.decode(ed["signature_b64"] as String)
        assertTrue(Crypto.ed25519Verify(pub, msg, sig))
    }

    @Test
    fun ed25519_sign_then_verify_matches_python_vector_message() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val ed = v["ed25519"] as Map<String, Any?>
        val seed = Base64Url.decode(ed["seed_b64"] as String)
        val msg = Base64Url.decode(ed["message_b64"] as String)
        val expectedSig = Base64Url.decode(ed["signature_b64"] as String)
        val sig = Crypto.ed25519Sign(seed, msg)
        assertArrayEquals(expectedSig, sig)
    }

    @Test
    fun ed25519_peer_vector() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val p = v["ed25519_peer"] as Map<String, Any?>
        val pub = Base64Url.decode(p["pub_raw_b64"] as String)
        val msg = Base64Url.decode(p["message_b64"] as String)
        val sig = Base64Url.decode(p["signature_b64"] as String)
        assertTrue(Crypto.ed25519Verify(pub, msg, sig))
    }

    @Test
    fun x25519_hkdf_matches_python() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val x = v["x25519_hkdf"] as Map<String, Any?>
        val aPriv = Base64Url.decode(x["a_priv_raw_b64"] as String)
        val bPub = Base64Url.decode(x["b_pub_raw_b64"] as String)
        val expectedShared = Base64Url.decode(x["shared_raw_b64"] as String)
        val expectedKey = Base64Url.decode(x["session_key_b64"] as String)
        val localShare = x["local_share_b64"] as String
        val peerShare = x["peer_share_b64"] as String

        val priv = org.bouncycastle.crypto.params.X25519PrivateKeyParameters(aPriv, 0)
        val shared = Crypto.x25519SharedRaw(priv, bPub)
        assertArrayEquals(expectedShared, shared)

        val key = Crypto.hkdfSha256SessionKey(localShare, peerShare, shared)
        assertArrayEquals(expectedKey, key)
    }

    @Test
    fun hkdf_accepts_padded_share_representations() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val x = v["x25519_hkdf"] as Map<String, Any?>
        val aPriv = Base64Url.decode(x["a_priv_raw_b64"] as String)
        val bPub = Base64Url.decode(x["b_pub_raw_b64"] as String)
        val expectedKey = Base64Url.decode(x["session_key_b64"] as String)
        val localShare = x["local_share_b64"] as String
        val peerShare = x["peer_share_b64"] as String
        fun pad(s: String) = s + "=".repeat((4 - s.length % 4) % 4)

        val priv = org.bouncycastle.crypto.params.X25519PrivateKeyParameters(aPriv, 0)
        val shared = Crypto.x25519SharedRaw(priv, bPub)
        assertArrayEquals(
            expectedKey,
            Crypto.hkdfSha256SessionKey(pad(localShare), pad(peerShare), shared)
        )
    }

    @Test
    fun pairing_mac_matches_python() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val pm = v["pairing_mac"] as Map<String, Any?>
        val code = pm["code"] as String
        val challenge = Base64Url.decode(pm["challenge_b64"] as String)
        val clientShare = pm["client_share"] as String
        val mac = pm["mac_b64"] as String
        val expectedMac = Crypto.pairingMac(code, challenge, clientShare)
        // Base64url may be represented with or without '=' padding depending on encoder.
        // Vectors are base64url; compare raw bytes to tolerate padding differences.
        fun pad(s:String)=s + "=".repeat((4 - s.length % 4) % 4)
        fun dec(s:String)=java.util.Base64.getUrlDecoder().decode(pad(s))
        assertArrayEquals(dec(mac), dec(expectedMac))
        assertTrue(Crypto.verifyPairingMac(code, challenge, clientShare, mac))
    }

    @Test
    fun aesgcm_decrypt_python_sealed() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val ag = v["aesgcm"] as Map<String, Any?>
        val key = Base64Url.decode(ag["session_key_b64"] as String)
        @Suppress("UNCHECKED_CAST")
        val frame = ag["sealed_frame"] as Map<String, Any?>
        val seq = (frame["seq"] as Number).toLong()
        val iv = Base64Url.decode(frame["iv"] as String)
        val ct = Base64Url.decode(frame["ct"] as String)
        val pt = Crypto.aesGcmOpen(key, seq, iv, ct)
        val gson = Gson()
        val got = String(pt, StandardCharsets.UTF_8)
        val expectedPtB64 = ag["plaintext_utf8_b64"] as String
        assertEquals(String(Base64Url.decode(expectedPtB64), StandardCharsets.UTF_8), got)
    }

    @Test
    fun aesgcm_encrypt_matches_python_sealed() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val ag = v["aesgcm"] as Map<String, Any?>
        val key = Base64Url.decode(ag["session_key_b64"] as String)
        @Suppress("UNCHECKED_CAST")
        val frame = ag["sealed_frame"] as Map<String, Any?>
        val seq = (frame["seq"] as Number).toLong()
        val expectedIv = Base64Url.decode(frame["iv"] as String)
        val expectedCt = Base64Url.decode(frame["ct"] as String)
        val pt = Base64Url.decode(ag["plaintext_utf8_b64"] as String)
        val (nonce, ct) = Crypto.aesGcmSeal(key, seq, pt)
        assertArrayEquals(expectedIv, nonce)
        assertArrayEquals(expectedCt, ct)
    }

    @Test
    fun aesgcm_tampered_rejected() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val ag = v["aesgcm"] as Map<String, Any?>
        val key = Base64Url.decode(ag["session_key_b64"] as String)
        @Suppress("UNCHECKED_CAST")
        val bad = (v["aesgcm_tampered"] as Map<String, Any?>)["sealed_frame_bad"] as Map<String, Any?>
        val seq = (bad["seq"] as Number).toLong()
        val iv = Base64Url.decode(bad["iv"] as String)
        val ct = Base64Url.decode(bad["ct"] as String)
        try {
            Crypto.aesGcmOpen(key, seq, iv, ct)
            fail("expected exception")
        } catch (e: Exception) {
            // expected (AEADBadTagException etc.)
            assertTrue(true)
        }
    }

    @Test
    fun aesgcm_replay_out_of_order_simulation() {
        val v = loadVectors()
        @Suppress("UNCHECKED_CAST")
        val ag = v["aesgcm"] as Map<String, Any?>
        val key = Base64Url.decode(ag["session_key_b64"] as String)
        @Suppress("UNCHECKED_CAST")
        val frame = ag["sealed_frame"] as Map<String, Any?>
        val seq = (frame["seq"] as Number).toLong()
        val iv = Base64Url.decode(frame["iv"] as String)
        val ct = Base64Url.decode(frame["ct"] as String)
        // simulate receiver expecting seq 1 -> out of order
        try {
            Crypto.aesGcmOpen(key, 1L, iv, ct)
            fail("expected failure due to wrong seq/AAD context in practice? no: our open takes seq param; caller must enforce seq order")
        } catch (e: Exception) {
            assertTrue(true)
        }
    }
}

package com.abinaavk.atsmonitor

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.util.Base64
import com.abinaavk.atsmonitor.core.AlertMode
import com.abinaavk.atsmonitor.core.AlertState
import com.abinaavk.atsmonitor.core.AppLock
import com.abinaavk.atsmonitor.core.MonitorAddress
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * What the app remembers, and the phone credential the Monitor gave it.
 *
 * The credential is encrypted with an AES key that lives in the Android keystore and never leaves it:
 *  - lock "fingerprint": the key can only be used after a fingerprint (or face) check, so the credential is unreadable
 *    until the person unlocks; a newly enrolled fingerprint invalidates the key, and the app asks for the password;
 *  - lock "password" or "off": a key without that requirement. With "password" the Monitor itself refuses the credential
 *    on its own, so the password is still needed; with "off" the app unlocks straight away.
 * The key for alerts is another one: it reads alerts and nothing else, so it can be used while the app is locked.
 * Nothing here is backed up or copied to another phone (see data_extraction_rules.xml).
 */
class Vault(context: Context) {
    private val prefs = context.getSharedPreferences("ats_monitor", Context.MODE_PRIVATE)
    private val keystore = KeyStore.getInstance(KEYSTORE).apply { load(null) }

    var address: MonitorAddress?
        get() = MonitorAddress.parseOrNull(prefs.getString("address", null))
        set(value) = prefs.edit().putString("address", value?.origin).apply()

    var lock: AppLock
        get() = AppLock.from(prefs.getString("lock", null))
        set(value) = prefs.edit().putString("lock", value.wire).apply()

    /** This phone's entry in the Monitor's Devices. Not a secret: it only says which entry is this phone, when it signs in without its key. */
    var deviceId: String
        get() = prefs.getString("device_id", null) ?: ""
        set(value) = prefs.edit().putString("device_id", value).apply()

    var backgroundedAt: Long?
        get() = prefs.getLong("backgrounded_at", 0L).takeIf { it > 0 }
        set(value) = prefs.edit().putLong("backgrounded_at", value ?: 0L).apply()

    /** When this phone gets alerts. Chosen by the person, so it outlives a key the Monitor ended. */
    var alertMode: AlertMode
        get() = AlertMode.from(prefs.getString("alert_mode", null))
        set(value) = prefs.edit().putString("alert_mode", value.wire).apply()

    var alertState: AlertState
        get() = AlertState(prefs.getLong("alert_last", 0), prefs.getLong("alert_failing", 0), prefs.getBoolean("alert_told", false))
        set(value) = prefs.edit().putLong("alert_last", value.last).putLong("alert_failing", value.failingSince).putBoolean("alert_told", value.told).apply()

    fun storeAlertKey(value: String, last: Long) {
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, key(ALERT_KEY, biometric = false)) }
        val sealed = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        prefs.edit().putString("alert_key", Base64.encodeToString(sealed, Base64.NO_WRAP)).putString("alert_iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP)).apply()
        alertState = AlertState(last)
    }

    fun readAlertKey(): String? = runCatching {
        val iv = Base64.decode(prefs.getString("alert_iv", null) ?: return null, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.DECRYPT_MODE, key(ALERT_KEY, biometric = false), GCMParameterSpec(128, iv)) }
        String(cipher.doFinal(Base64.decode(prefs.getString("alert_key", null), Base64.NO_WRAP)), Charsets.UTF_8)
    }.getOrNull()

    fun forgetAlertKey() = prefs.edit().remove("alert_key").remove("alert_iv").apply()

    val registered: Boolean get() = prefs.contains("credential")

    val credentialNeedsFingerprint: Boolean get() = prefs.getBoolean("credential_biometric", false)

    /** Store the credential readable without a fingerprint (lock "password" or "off"). */
    fun storePlain(credential: String) {
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, key(PLAIN_KEY, biometric = false)) }
        save(cipher, credential, biometric = false)
    }

    /** A cipher that encrypts with the fingerprint key; pass it to the fingerprint prompt, then to [storeWithFingerprint]. */
    fun fingerprintEncryptCipher(): Cipher {
        keystore.deleteEntry(BIOMETRIC_KEY)
        return Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, key(BIOMETRIC_KEY, biometric = true)) }
    }

    fun storeWithFingerprint(unlockedCipher: Cipher, credential: String) = save(unlockedCipher, credential, biometric = true)

    /** A cipher that decrypts the fingerprint-protected credential once the prompt unlocks it, or null if the key is gone. */
    fun fingerprintDecryptCipher(): Cipher? = try {
        val iv = Base64.decode(prefs.getString("credential_iv", null) ?: return null, Base64.NO_WRAP)
        Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.DECRYPT_MODE, key(BIOMETRIC_KEY, biometric = true), GCMParameterSpec(128, iv)) }
    } catch (e: KeyPermanentlyInvalidatedException) {
        null
    }

    fun readWithFingerprint(unlockedCipher: Cipher): String? = decrypt(unlockedCipher)

    fun readPlain(): String? {
        if (credentialNeedsFingerprint) return null
        val iv = Base64.decode(prefs.getString("credential_iv", null) ?: return null, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.DECRYPT_MODE, key(PLAIN_KEY, biometric = false), GCMParameterSpec(128, iv)) }
        return decrypt(cipher)
    }

    /** Forget the Monitor and this phone's registration (sign out, or a new Monitor address). */
    fun forget() {
        prefs.edit().remove("credential").remove("credential_iv").remove("credential_biometric").remove("lock").remove("alert_mode").remove("device_id").apply()
        forgetAlertKey()
        keystore.deleteEntry(BIOMETRIC_KEY)
        keystore.deleteEntry(PLAIN_KEY)
        keystore.deleteEntry(ALERT_KEY)
    }

    private fun save(cipher: Cipher, credential: String, biometric: Boolean) {
        val sealed = cipher.doFinal(credential.toByteArray(Charsets.UTF_8))
        prefs.edit()
            .putString("credential", Base64.encodeToString(sealed, Base64.NO_WRAP))
            .putString("credential_iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putBoolean("credential_biometric", biometric)
            .apply()
    }

    private fun decrypt(cipher: Cipher): String? = runCatching {
        String(cipher.doFinal(Base64.decode(prefs.getString("credential", null), Base64.NO_WRAP)), Charsets.UTF_8)
    }.getOrNull()

    private fun key(alias: String, biometric: Boolean): SecretKey {
        (keystore.getEntry(alias, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val spec = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .apply {
                if (biometric) {
                    setUserAuthenticationRequired(true)
                    setInvalidatedByBiometricEnrollment(true)
                }
            }
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE).apply { init(spec) }.generateKey()
    }

    companion object {
        private const val KEYSTORE = "AndroidKeyStore"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val PLAIN_KEY = "ats_credential"
        private const val ALERT_KEY = "ats_alerts"
        private const val BIOMETRIC_KEY = "ats_credential_fingerprint"
    }
}

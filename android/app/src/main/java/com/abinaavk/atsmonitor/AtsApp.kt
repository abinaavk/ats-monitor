package com.abinaavk.atsmonitor

import android.app.Application
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner

class AtsApp : Application() {
    lateinit var model: AppModel
        private set

    override fun onCreate() {
        super.onCreate()
        model = AppModel(Vault(this)) { Alerts.apply(this) }
        Alerts.apply(this)
        // Lock again after the whole app has been in the background for a while (see LockPolicy).
        ProcessLifecycleOwner.get().lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) = model.onResume(System.currentTimeMillis())
            override fun onStop(owner: LifecycleOwner) = model.onBackground(System.currentTimeMillis())
        })
    }
}

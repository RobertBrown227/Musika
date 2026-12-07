package io.github.musika.mobile

import android.app.Application
import io.github.musika.mobile.data.AppContainer

/**
 * Application entry point. Builds the manual container and reconciles the
 * app-managed library with Room on a background scope at launch.
 */
class MusikaApp : Application() {

    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
        container.launchInitialReconcile()
    }
}

package io.github.musika.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import io.github.musika.mobile.ui.navigation.MusikaAppShell
import io.github.musika.mobile.ui.theme.MusikaTheme

/**
 * Single activity for Musika Mobile. The whole UI is Compose; the shell owns
 * navigation, bottom bar and the mini player slot.
 */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MusikaTheme {
                MusikaAppShell()
            }
        }
    }
}

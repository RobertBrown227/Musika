# Musika release (R8) rules.
#
# Keep the pieces that later tickets use reflectively or through generated code.
# Everything else is fair game for shrinking and obfuscation.

# --- Room ---------------------------------------------------------------
# Room generates implementations of @Dao/@Database at compile time; the
# annotated types are referenced by name from the generated code.
-keep class * extends androidx.room.RoomDatabase { <init>(); }
-keep @androidx.room.Entity class * { *; }
-keep @androidx.room.Dao interface * { *; }
-keepclassmembers class * {
    @androidx.room.* <methods>;
}
-dontwarn androidx.room.paging.**

# --- Media3 -------------------------------------------------------------
# MediaSessionService, PlayerNotificationManager and session callbacks are
# resolved from the manifest and by class name at runtime.
-keep class androidx.media3.session.** { *; }
-keep class androidx.media3.exoplayer.** { *; }
-keep class androidx.media3.common.** { *; }
-keep class androidx.media3.ui.** { *; }
-dontwarn androidx.media3.**

# --- kotlinx.serialization ---------------------------------------------
# Serializers are looked up from the companion object / @Serializable metadata.
-if @kotlinx.serialization.Serializable class **
-keepclassmembers class <1> {
    static <1>$Companion Companion;
}
-if @kotlinx.serialization.Serializable class ** {
    static **$* *;
}
-keepclassmembers class <2>$<3> {
    kotlinx.serialization.KSerializer serializer(...);
}
-keepclassmembers class **$Companion {
    kotlinx.serialization.KSerializer serializer(...);
}
-keepattributes *Annotation*, InnerClasses, Signature, RuntimeVisibleAnnotations

# --- OkHttp / Okio ------------------------------------------------------
-dontwarn okhttp3.**
-dontwarn okio.**
-dontwarn org.conscrypt.**
-keepnames class okhttp3.internal.publicsuffix.PublicSuffixDatabase

# --- ZXing Android Embedded --------------------------------------------
-keep class com.journeyapps.barcodescanner.** { *; }
-keep class com.google.zxing.** { *; }
-dontwarn com.google.zxing.**

# --- Coil ---------------------------------------------------------------
-dontwarn coil.**

# --- Kotlin metadata used by reflection / Compose ----------------------
-keepattributes SourceFile,LineNumberTable
-keep class kotlin.Metadata { *; }

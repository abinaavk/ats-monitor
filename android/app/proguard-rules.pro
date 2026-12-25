# kotlinx.serialization keeps its generated serializers.
-keepattributes *Annotation*, InnerClasses
-keep,includedescriptorclasses class com.abinaavk.atsmonitor.core.**$$serializer { *; }
-keepclassmembers class com.abinaavk.atsmonitor.core.** { *** Companion; }
-keepclasseswithmembers class com.abinaavk.atsmonitor.core.** { kotlinx.serialization.KSerializer serializer(...); }

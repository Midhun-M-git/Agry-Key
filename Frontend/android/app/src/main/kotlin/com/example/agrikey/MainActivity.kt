package com.example.agrikey

import android.app.ActivityManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private var player: AudioTrack? = null

    private fun releasePlayer() {
        player?.release()
        player = null
    }

    override fun onStop() {
        releasePlayer()
        super.onStop()
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "agrikey/sync")
            .setMethodCallHandler { _, result ->
                val allowed = runCatching {
                    val battery = getSystemService(BATTERY_SERVICE) as android.os.BatteryManager
                    val network = getSystemService(CONNECTIVITY_SERVICE) as android.net.ConnectivityManager
                    val caps = network.getNetworkCapabilities(network.activeNetwork)
                    battery.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY) in 21..100 &&
                        caps != null && caps.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED) &&
                        (caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI) ||
                         caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_ETHERNET) ||
                         (caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_CELLULAR) &&
                          caps.linkDownstreamBandwidthKbps >= 10000))
                }.getOrDefault(false)
                result.success(allowed)
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "agrikey/pcm")
            .setMethodCallHandler { call, result ->
                try {
                    when (call.method) {
                        "start" -> {
                            releasePlayer()
                            val minimum = AudioTrack.getMinBufferSize(24000,
                                AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
                            require(minimum > 0)
                            player = AudioTrack.Builder()
                                .setAudioAttributes(AudioAttributes.Builder()
                                    .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                                .setAudioFormat(AudioFormat.Builder().setSampleRate(24000)
                                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                                .setBufferSizeInBytes(maxOf(minimum, 9600)).build()
                            player!!.play()
                            result.success(null)
                        }
                        "write" -> {
                            val bytes = call.arguments as ByteArray
                            result.success(player!!.write(bytes, 0, bytes.size, AudioTrack.WRITE_NON_BLOCKING))
                        }
                        "interrupt" -> {
                            player?.apply { pause(); flush(); play() }
                            result.success(null)
                        }
                        "stop" -> { releasePlayer(); result.success(null) }
                        else -> result.notImplemented()
                    }
                } catch (e: Exception) {
                    releasePlayer()
                    result.error("audio", "Audio output unavailable", null)
                }
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "agrikey/media")
            .setMethodCallHandler { call, result ->
                if (call.method != "singlePlayer") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val manager = getSystemService(ACTIVITY_SERVICE) as ActivityManager
                val memory = ActivityManager.MemoryInfo()
                manager.getMemoryInfo(memory)
                result.success(manager.isLowRamDevice || memory.lowMemory ||
                    memory.totalMem <= 3L * 1024 * 1024 * 1024)
            }
    }
}

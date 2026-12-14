import 'visible_video.dart';
import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';
import '../models/weather.dart';

String weatherCondition(String condition, bool ml) => ml
    ? const {
          'clear sky': 'തെളിഞ്ഞ ആകാശം',
          'mainly clear': 'പൊതുവേ തെളിഞ്ഞ ആകാശം',
          'foggy': 'മൂടൽമഞ്ഞ്',
          'snow': 'മഞ്ഞുവീഴ്ച',
          'rain showers': 'മഴച്ചാറൽ',
          'thunderstorm': 'ഇടിമിന്നലോടുകൂടിയ മഴ',
          'partly cloudy': 'ഭാഗികമായി മേഘാവൃതം',
          'cloudy': 'മേഘാവൃതം',
          'overcast': 'മൂടിക്കെട്ടിയ ആകാശം',
          'rain': 'മഴ',
          'light rain': 'ചെറിയ മഴ',
          'drizzle': 'ചാറ്റൽ മഴ'
        }[condition.toLowerCase()] ??
        condition
    : condition;

enum WeatherScene { sunny, morning, evening, rainy, night, cloudy, snowy }

enum WeatherPeriod { morning, noon, afternoon, evening, night }

WeatherPeriod weatherPeriod(WeatherData? data) {
  final offset = data?.utcOffsetSeconds;
  final hour = offset == null
      ? DateTime.now().hour
      : DateTime.now().toUtc().add(Duration(seconds: offset)).hour;
  final day = data?.isDay ?? (hour >= 6 && hour < 19);
  if (!day) return WeatherPeriod.night;
  if (hour < 11) return WeatherPeriod.morning;
  if (hour < 14) return WeatherPeriod.noon;
  if (hour < 17) return WeatherPeriod.afternoon;
  return WeatherPeriod.evening;
}

String periodLabel(WeatherPeriod period, bool ml) => ml
    ? const [
        'രാവിലെ',
        'ഉച്ച',
        'ഉച്ചകഴിഞ്ഞ്',
        'വൈകുന്നേരം',
        'രാത്രി'
      ][period.index]
    : const ['Morning', 'Noon', 'Afternoon', 'Evening', 'Night'][period.index];

WeatherScene resolveWeatherScene(WeatherData? weather,
    [WeatherScene? override]) {
  if (override != null) return override;
  final period = weatherPeriod(weather);
  final cond = (weather?.condition ?? '').toLowerCase();

  if (cond.contains('snow')) {
    return WeatherScene.snowy;
  }
  if (cond.contains('rain') ||
      cond.contains('storm') ||
      cond.contains('drizzle') ||
      cond.contains('shower') ||
      (weather?.rainfallMm ?? 0) >= 0.2) {
    return WeatherScene.rainy;
  }
  if (cond == 'partly cloudy') {
    if (period == WeatherPeriod.morning) return WeatherScene.morning;
    if (period == WeatherPeriod.evening) return WeatherScene.evening;
    if (period == WeatherPeriod.night) return WeatherScene.night;
  }
  if (cond.contains('cloud') ||
      cond.contains('overcast') ||
      cond.contains('mist') ||
      cond.contains('fog')) {
    return WeatherScene.cloudy;
  }
  if (period == WeatherPeriod.night) return WeatherScene.night;
  if (period == WeatherPeriod.evening) return WeatherScene.evening;
  if (period == WeatherPeriod.morning) return WeatherScene.morning;
  return WeatherScene.sunny;
}

String videoAssetForScene(WeatherScene scene) {
  switch (scene) {
    case WeatherScene.sunny:
      return 'assets/videos/weather-sunny.mp4';
    case WeatherScene.evening:
    case WeatherScene.morning:
      return 'assets/videos/weather-morning.mp4';
    case WeatherScene.rainy:
      return 'assets/videos/weather-rainy.mp4';
    case WeatherScene.night:
      return 'assets/videos/weather-night.mp4';
    case WeatherScene.cloudy:
      return 'assets/videos/weather-cloudy.mp4';
    case WeatherScene.snowy:
      return 'assets/videos/weather-snowy.mp4';
  }
}

class WeatherVideoBanner extends StatefulWidget {
  final WeatherScene scene;
  final bool header;
  final WeatherPeriod? period;
  final Widget child;
  final VoidCallback? onTap;

  const WeatherVideoBanner({
    super.key,
    required this.scene,
    required this.child,
    this.header = false,
    this.period,
    this.onTap,
  });

  @override
  State<WeatherVideoBanner> createState() => _WeatherVideoBannerState();
}

class _WeatherVideoBannerState extends State<WeatherVideoBanner>
    with WidgetsBindingObserver, VisibleVideo {
  @override
  void initState() {
    super.initState();
    _loadVideo(widget.scene);
  }

  @override
  void didUpdateWidget(covariant WeatherVideoBanner oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.scene != widget.scene) {
      _loadVideo(widget.scene);
    }
  }

  Future<void> _loadVideo(WeatherScene scene) async {
    if (!widget.header) await loadAsset(videoAssetForScene(scene));
  }

  @override
  Widget build(BuildContext context) =>
      widget.header ? _content(context) : visibleOnly(_content(context));

  Widget _content(BuildContext context) {
    return ClipRRect(
      borderRadius:
          widget.header ? BorderRadius.zero : BorderRadius.circular(24),
      child: Material(
        color: const Color(0xFF153822),
        child: InkWell(
          onTap: widget.onTap,
          child: Stack(
            children: [
              if (video != null && video!.value.isInitialized)
                Positioned.fill(
                  child: FittedBox(
                    fit: BoxFit.cover,
                    child: SizedBox(
                      width: video!.value.size.width,
                      height: video!.value.size.height,
                      child: VideoPlayer(video!),
                    ),
                  ),
                )
              else
                Positioned.fill(
                    child: stillFrame(videoAssetForScene(widget.scene))),
              Positioned.fill(
                  child: ColoredBox(
                      color: switch (widget.period) {
                WeatherPeriod.morning => const Color(0x35f5ac52),
                WeatherPeriod.evening => const Color(0x61bd491b),
                WeatherPeriod.night => const Color(0x78041839),
                _ => Colors.transparent,
              })),
              Positioned.fill(
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.centerLeft,
                      end: Alignment.centerRight,
                      colors: [
                        Colors.black.withValues(alpha: 0.74),
                        Colors.black.withValues(alpha: 0.48),
                        Colors.black.withValues(alpha: 0.25),
                      ],
                    ),
                  ),
                ),
              ),
              Padding(
                padding:
                    widget.header ? EdgeInsets.zero : const EdgeInsets.all(20),
                child: widget.child,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

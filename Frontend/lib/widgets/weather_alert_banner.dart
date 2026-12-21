import 'package:flutter/material.dart';
import '../models/weather.dart';

class ResolvedWeatherAlert {
  final WeatherAlertLevel level;
  final String badge;
  final String message;
  final String? guidance;
  final String? sourceLabel;
  final bool isOfficial;

  const ResolvedWeatherAlert({
    required this.level,
    required this.badge,
    required this.message,
    this.guidance,
    this.sourceLabel,
    this.isOfficial = false,
  });

  String get spokenText =>
      [badge, message, if (guidance != null) guidance!].join('. ');
}

/// Subtle dashboard canvas tint so extreme alerts visually transform the app immediately.
Color scaffoldTintForAlert(WeatherAlertLevel level) {
  switch (level) {
    case WeatherAlertLevel.red:
      return const Color(0xFFFEF2F2);
    case WeatherAlertLevel.heatStroke:
      return const Color(0xFFFFF5EB);
    case WeatherAlertLevel.orange:
      return const Color(0xFFFFF7ED);
    case WeatherAlertLevel.yellow:
    case WeatherAlertLevel.advisory:
    case WeatherAlertLevel.none:
      return const Color(0xFFF5FAF5);
  }
}

/// Picks the single highest-severity active weather alert across official
/// NDMA SACHET (IMD/SDMA CAP) bulletins and IMD-aligned forecast thresholds.
ResolvedWeatherAlert? resolveHighestWeatherAlert(
  WeatherData? weather, {
  required bool ml,
  DateTime? now,
}) {
  if (weather == null) return null;
  final refNow = now ?? DateTime.now();
  final candidates = <ResolvedWeatherAlert>[];

  // 1. Official NDMA SACHET / IMD-SDMA CAP alerts (never expired)
  for (final alert in weather.officialAlerts) {
    if (alert.level == WeatherAlertLevel.none) continue;
    final exp =
        alert.expires != null ? DateTime.tryParse(alert.expires!) : null;
    if (alert.expires != null && (exp == null || !exp.isAfter(refNow))) {
      continue;
    }
    final msg = (ml && alert.headlineMl.trim().isNotEmpty)
        ? alert.headlineMl.trim()
        : (alert.headlineEn.trim().isNotEmpty
            ? alert.headlineEn.trim()
            : alert.event);
    candidates.add(ResolvedWeatherAlert(
      level: alert.level,
      badge: _badgeFor(alert.level, ml: ml, isOfficial: alert.isOfficial),
      message: msg,
      guidance: alert.level == WeatherAlertLevel.heatStroke
          ? _heatStrokeGuidance(ml)
          : alert.instruction,
      sourceLabel: alert.isOfficial ? 'IMD / NDMA SACHET' : alert.source,
      isOfficial: alert.isOfficial,
    ));
  }

  // 2. Current heat-stroke safety check (air temp >= 40°C or feels-like >= 42°C)
  final feelsLike = weather.feelsLike;
  if (weather.isRecent(refNow) &&
      (weather.temperature >= 40 || (feelsLike != null && feelsLike >= 42))) {
    final t = weather.temperature.round();
    final f = feelsLike?.round();
    candidates.add(ResolvedWeatherAlert(
      level: WeatherAlertLevel.heatStroke,
      badge: _badgeFor(WeatherAlertLevel.heatStroke, ml: ml, isOfficial: false),
      message: f != null
          ? (ml
              ? 'കടുത്ത ചൂട് ($t°C, അനുഭവപ്പെടുന്നത് $f°C). സൂര്യാഘാത സാധ്യത കൂടുതലാണ്.'
              : 'Extreme heat ($t°C, feels like $f°C). High risk of heat stroke.')
          : (ml
              ? 'കടുത്ത ചൂട് ($t°C). സൂര്യാഘാത സാധ്യത കൂടുതലാണ്.'
              : 'Extreme heat ($t°C). High risk of heat stroke.'),
      guidance: _heatStrokeGuidance(ml),
      sourceLabel: 'Open-Meteo',
    ));
  }

  // 3. IMD-aligned forecast thresholds
  for (final day in weather.upcoming(refNow)) {
    final when = weather.dayLabel(day, ml, refNow);
    final forecastLabel = ml ? 'പ്രവചനം' : 'Forecast';
    final rain = day.precipitationMm;
    if (rain != null && rain >= 204.5) {
      final mm = rain.toStringAsFixed(0);
      candidates.add(ResolvedWeatherAlert(
        level: WeatherAlertLevel.red,
        badge: _badgeFor(WeatherAlertLevel.red, ml: ml, isOfficial: false),
        message: ml
            ? '$when · $forecastLabel. അതിതീവ്ര മഴയ്ക്ക് സാധ്യത (${mm}mm). ഉടൻ സുരക്ഷാ നടപടികൾ സ്വീകരിക്കുക; വെള്ളപ്പൊക്ക സാധ്യതയുള്ള ഇടങ്ങൾ ഒഴിവാക്കുക.'
            : '$when · $forecastLabel. Extremely heavy rain forecast (${mm}mm). Take immediate action and stay away from flooded fields.',
        guidance: ml
            ? 'വൈദ്യുതി/കീടനാശിനി പ്രവർത്തനങ്ങൾ നിർത്തിവയ്ക്കുക; കന്നുകാലികളെ സുരക്ഷിത സ്ഥാനത്തേക്ക് മാറ്റുക.'
            : 'Halt spraying and electrical work; move livestock to safe shelter.',
        sourceLabel: 'Open-Meteo · IMD scale',
      ));
    } else if (rain != null && rain >= 115.6) {
      final mm = rain.toStringAsFixed(0);
      candidates.add(ResolvedWeatherAlert(
        level: WeatherAlertLevel.orange,
        badge: _badgeFor(WeatherAlertLevel.orange, ml: ml, isOfficial: false),
        message: ml
            ? '$when · $forecastLabel. വളരെ ശക്തമായ മഴയ്ക്ക് സാധ്യത (${mm}mm). നീർച്ചാലുകൾ വൃത്തിയാക്കുക; വിളവെടുത്തവ സുരക്ഷിതമായി സൂക്ഷിക്കുക.'
            : '$when · $forecastLabel. Very heavy rain forecast (${mm}mm). Clear drainage channels and protect harvested produce.',
        guidance: ml
            ? 'മഴ കഴിയുന്നത് വരെ സ്പ്രേയിംഗ് മാറ്റിവയ്ക്കുക.'
            : 'Postpone spraying until heavy rain passes.',
        sourceLabel: 'Open-Meteo · IMD scale',
      ));
    } else if (rain != null && rain >= 50) {
      final mm = rain.toStringAsFixed(0);
      candidates.add(ResolvedWeatherAlert(
        level: WeatherAlertLevel.yellow,
        badge: _badgeFor(WeatherAlertLevel.yellow, ml: ml, isOfficial: false),
        message: ml
            ? '$when · $forecastLabel. കനത്ത മഴയ്ക്ക് സാധ്യതയുണ്ട് (${mm}mm). പാടത്ത് വെള്ളക്കെട്ട് ഒഴിവാക്കാൻ നീർച്ചാലുകൾ ഒരുക്കുക; സ്പ്രേയിംഗ് മാറ്റിവയ്ക്കുക.'
            : '$when · $forecastLabel. Heavy rain expected (${mm}mm). Improve field drainage and postpone spraying.',
        sourceLabel: 'Open-Meteo',
      ));
    }

    if (day.minTemp <= 0) {
      final tMin = day.minTemp.toStringAsFixed(0);
      candidates.add(ResolvedWeatherAlert(
        level: WeatherAlertLevel.orange,
        badge: ml ? 'അതിശൈത്യ മുന്നറിയിപ്പ്' : 'FROST ALERT',
        message: ml
            ? '$when · $forecastLabel. അതിശൈത്യ സാധ്യത ($tMin°C). ലോലമായ വിളകൾക്ക് സംരക്ഷണം നൽകുക.'
            : '$when · $forecastLabel. Frost risk expected ($tMin°C). Protect sensitive crops.',
        sourceLabel: 'Open-Meteo',
      ));
    }

    if (day.maxTemp >= 40) {
      final temp = day.maxTemp.toStringAsFixed(0);
      candidates.add(ResolvedWeatherAlert(
        level: WeatherAlertLevel.heatStroke,
        badge:
            _badgeFor(WeatherAlertLevel.heatStroke, ml: ml, isOfficial: false),
        message: ml
            ? '$when · $forecastLabel. ഉഷ്ണതരംഗ / സൂര്യാഘാത സാധ്യത ($temp°C). പകൽ 11–3 വരെ തുറസ്സായ കൃഷിപ്പണി ഒഴിവാക്കുക.'
            : '$when · $forecastLabel. Heat stroke risk ($temp°C). Avoid open-field work between 11 AM and 3 PM.',
        guidance: _heatStrokeGuidance(ml),
        sourceLabel: 'Open-Meteo',
      ));
    } else if (day.maxTemp >= 35) {
      final temp = day.maxTemp.toStringAsFixed(0);
      candidates.add(ResolvedWeatherAlert(
        level: WeatherAlertLevel.yellow,
        badge: ml ? 'ചൂട് മുന്നറിയിപ്പ്' : 'HEAT ADVISORY',
        message: ml
            ? '$when · $forecastLabel. ചൂട് കൂടാൻ സാധ്യതയുണ്ട് ($temp°C). ജലസേചനം ശ്രദ്ധിക്കുക; ഉച്ചസമയത്തെ കൃഷിപ്പണി ഒഴിവാക്കുക.'
            : '$when · $forecastLabel. It may get hot ($temp°C). Check irrigation and avoid field work during peak heat.',
        sourceLabel: 'Open-Meteo',
      ));
    }
  }

  if (candidates.isEmpty) return null;
  // Keep official alerts first and prefer the earliest forecast on a tie.
  return candidates
      .reduce((a, b) => b.level.priority > a.level.priority ? b : a);
}

String _heatStrokeGuidance(bool ml) => ml
    ? 'ധാരാളം വെള്ളം കുടിക്കുക · 11 AM–3 PM തണലിൽ വിശ്രമിക്കുക · തലകറക്കം തോന്നിയാൽ ഉടൻ വൈദ്യസഹായം തേടുക'
    : 'Drink water often · Stay shaded 11 AM–3 PM · Seek medical help for dizziness or nausea';

String _badgeFor(
  WeatherAlertLevel level, {
  required bool ml,
  required bool isOfficial,
}) {
  final suffix = isOfficial ? (ml ? ' · ഔദ്യോഗികം' : ' · OFFICIAL') : '';
  switch (level) {
    case WeatherAlertLevel.red:
      return (ml ? 'റെഡ് അലർട്ട്' : 'RED ALERT') + suffix;
    case WeatherAlertLevel.heatStroke:
      return (ml ? 'സൂര്യാഘാത ജാഗ്രത' : 'HEAT STROKE ALERT') + suffix;
    case WeatherAlertLevel.orange:
      return (ml ? 'ഓറഞ്ച് അലർട്ട്' : 'ORANGE ALERT') + suffix;
    case WeatherAlertLevel.yellow:
      return (ml ? 'യെല്ലോ അലർട്ട്' : 'YELLOW ALERT') + suffix;
    case WeatherAlertLevel.advisory:
    case WeatherAlertLevel.none:
      return (ml ? 'കാലാവസ്ഥാ മുന്നറിയിപ്പ്' : 'WEATHER ALERT') + suffix;
  }
}

class WeatherAlertBanner extends StatelessWidget {
  const WeatherAlertBanner({
    super.key,
    required this.alert,
    required this.ml,
    required this.onTap,
    required this.onListen,
  });

  final ResolvedWeatherAlert alert;
  final bool ml;
  final VoidCallback onTap;
  final VoidCallback onListen;

  @override
  Widget build(BuildContext context) {
    final style = _styleFor(alert.level);

    return Material(
      color: Colors.transparent,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Container(
          width: double.infinity,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            gradient: LinearGradient(
              colors: style.gradient,
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
            ),
            border: Border.all(
                color: style.border, width: style.isSevere ? 1.8 : 1.4),
            borderRadius: BorderRadius.circular(18),
            boxShadow: [
              BoxShadow(
                color: style.shadow
                    .withValues(alpha: style.isSevere ? 0.30 : 0.14),
                blurRadius: style.isSevere ? 16 : 12,
                offset: const Offset(0, 5),
              ),
            ],
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(
                  color: style.iconBg,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(style.icon, color: style.iconFg, size: 22),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      alert.badge,
                      style: TextStyle(
                        color: style.badgeColor,
                        fontSize: 11,
                        fontWeight: FontWeight.w900,
                        letterSpacing: 0.6,
                      ),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      alert.message,
                      style: TextStyle(
                        color: style.bodyColor,
                        fontSize: 13.5,
                        fontWeight: FontWeight.w700,
                        height: 1.4,
                      ),
                    ),
                    if (alert.guidance != null &&
                        alert.guidance!.isNotEmpty) ...[
                      const SizedBox(height: 6),
                      Text(
                        alert.guidance!,
                        style: TextStyle(
                          color: style.guidanceColor,
                          fontSize: 11.5,
                          fontWeight: FontWeight.w600,
                          height: 1.35,
                        ),
                      ),
                    ],
                    if (alert.sourceLabel != null) ...[
                      const SizedBox(height: 5),
                      Text(
                        alert.sourceLabel!,
                        style: TextStyle(
                          color: style.sourceColor,
                          fontSize: 10.5,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(width: 6),
              Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  IconButton(
                    visualDensity: VisualDensity.compact,
                    tooltip: ml ? 'കേൾക്കുക' : 'Listen',
                    style: IconButton.styleFrom(
                      backgroundColor: style.listenBg,
                    ),
                    icon: Icon(
                      Icons.volume_up_rounded,
                      size: 18,
                      color: style.listenFg,
                    ),
                    onPressed: onListen,
                  ),
                  Icon(
                    Icons.chevron_right_rounded,
                    size: 20,
                    color: style.badgeColor,
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _AlertPalette {
  const _AlertPalette({
    required this.gradient,
    required this.border,
    required this.shadow,
    required this.iconBg,
    required this.iconFg,
    required this.badgeColor,
    required this.bodyColor,
    required this.guidanceColor,
    required this.sourceColor,
    required this.listenBg,
    required this.listenFg,
    required this.icon,
    required this.isSevere,
  });

  final List<Color> gradient;
  final Color border;
  final Color shadow;
  final Color iconBg;
  final Color iconFg;
  final Color badgeColor;
  final Color bodyColor;
  final Color guidanceColor;
  final Color sourceColor;
  final Color listenBg;
  final Color listenFg;
  final IconData icon;
  final bool isSevere;
}

_AlertPalette _styleFor(WeatherAlertLevel level) {
  switch (level) {
    case WeatherAlertLevel.red:
      return _AlertPalette(
        gradient: const [Color(0xFF7F1D1D), Color(0xFFDC2626)],
        border: const Color(0xFFFCA5A5),
        shadow: const Color(0xFF991B1B),
        iconBg: Colors.white.withValues(alpha: 0.2),
        iconFg: Colors.white,
        badgeColor: const Color(0xFFFEE2E2),
        bodyColor: Colors.white,
        guidanceColor: Colors.white.withValues(alpha: 0.92),
        sourceColor: Colors.white70,
        listenBg: Colors.white.withValues(alpha: 0.2),
        listenFg: Colors.white,
        icon: Icons.emergency_rounded,
        isSevere: true,
      );
    case WeatherAlertLevel.heatStroke:
      return _AlertPalette(
        gradient: const [Color(0xFF991B1B), Color(0xFFD97706)],
        border: const Color(0xFFFDE68A),
        shadow: const Color(0xFFB45309),
        iconBg: Colors.white.withValues(alpha: 0.22),
        iconFg: Colors.white,
        badgeColor: const Color(0xFFFEF3C7),
        bodyColor: Colors.white,
        guidanceColor: Colors.white.withValues(alpha: 0.94),
        sourceColor: Colors.white70,
        listenBg: Colors.white.withValues(alpha: 0.22),
        listenFg: Colors.white,
        icon: Icons.wb_sunny_rounded,
        isSevere: true,
      );
    case WeatherAlertLevel.orange:
      return _AlertPalette(
        gradient: const [Color(0xFF9A3412), Color(0xFFEA580C)],
        border: const Color(0xFFFDBA74),
        shadow: const Color(0xFFC2410C),
        iconBg: Colors.white.withValues(alpha: 0.2),
        iconFg: Colors.white,
        badgeColor: const Color(0xFFFFEDD5),
        bodyColor: Colors.white,
        guidanceColor: Colors.white.withValues(alpha: 0.92),
        sourceColor: Colors.white70,
        listenBg: Colors.white.withValues(alpha: 0.2),
        listenFg: Colors.white,
        icon: Icons.warning_rounded,
        isSevere: true,
      );
    case WeatherAlertLevel.yellow:
    case WeatherAlertLevel.advisory:
    case WeatherAlertLevel.none:
      return _AlertPalette(
        gradient: const [Color(0xFFFFF4E0), Color(0xFFFFE9C7)],
        border: const Color(0xFFF59E0B),
        shadow: const Color(0xFFD97706),
        iconBg: const Color(0xFFD97706),
        iconFg: Colors.white,
        badgeColor: const Color(0xFF9A3412),
        bodyColor: const Color(0xFF5C2100),
        guidanceColor: const Color(0xFF7C2D12),
        sourceColor: const Color(0xFF9A3412).withValues(alpha: 0.78),
        listenBg: Colors.white.withValues(alpha: 0.7),
        listenFg: const Color(0xFF9A3412),
        icon: Icons.warning_amber_rounded,
        isSevere: false,
      );
  }
}

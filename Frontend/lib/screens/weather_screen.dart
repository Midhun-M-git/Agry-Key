import '../services/api_service.dart';
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geocoding/geocoding.dart';
import '../core/locale_provider.dart';
import '../l10n/app_localizations.dart';
import '../models/weather.dart';
import '../services/weather_service.dart';
import '../services/tts_service.dart';
import '../services/voice_navigation_service.dart';
import '../widgets/voice_text_field.dart';
import '../widgets/weather_alert_banner.dart';
import '../widgets/weather_video_banner.dart';
import 'market_screen.dart';
import 'profile_screen.dart';

class WeatherScreen extends ConsumerStatefulWidget {
  const WeatherScreen({super.key, this.initial, this.location});
  final WeatherData? initial;
  final String? location;

  @override
  ConsumerState<WeatherScreen> createState() => _WeatherScreenState();
}

class _WeatherScreenState extends ConsumerState<WeatherScreen> {
  final _search = TextEditingController();
  WeatherData? _data;
  String? _place;
  WeatherScene? _preview;
  bool _loading = false;
  bool _failed = false;
  bool _searching = false;
  int _request = 0;
  DateTime? _lastAttempt;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _data = widget.initial;
    _place = widget.location;
    _load();
    _timer = Timer.periodic(const Duration(minutes: 1), (_) {
      if (ModalRoute.of(context)?.isCurrent != true ||
          WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
        return;
      }
      final time = _lastAttempt;
      if (!_loading &&
          time != null &&
          DateTime.now().difference(time).inMinutes >= 15) {
        _load();
      } else {
        setState(() {});
      }
    });
  }

  Future<void> _load({String? query}) async {
    _lastAttempt = DateTime.now();
    final request = ++_request;
    setState(() {
      _loading = true;
      _failed = false;
    });
    try {
      var lat = _data?.latitude;
      var lng = _data?.longitude;
      if (query != null) {
        List<Location> matches;
        try {
          matches = await locationFromAddress(query)
              .timeout(const Duration(seconds: 6));
        } on Exception {
          matches = const [];
        }
        if (!mounted || request != _request) return;
        if (matches.isNotEmpty) {
          lat = matches.first.latitude;
          lng = matches.first.longitude;
        } else {
          final places = await ApiService.searchPlaces(query);
          if (!mounted || request != _request) return;
          if (places.isEmpty) throw StateError('Location unavailable');
          final chosen = places.length == 1
              ? places.single
              : await showModalBottomSheet<Map<String, dynamic>>(
                  context: context,
                  builder: (sheet) => ListView(shrinkWrap: true, children: [
                    for (final item in places)
                      ListTile(
                          title: Text(item['formatted_address'].toString()),
                          onTap: () => Navigator.pop(sheet, item)),
                  ]),
                );
          if (!mounted || request != _request || chosen == null) return;
          lat = (chosen['latitude'] as num).toDouble();
          lng = (chosen['longitude'] as num).toDouble();
          query = [chosen['locality'], chosen['district'], chosen['state']]
              .whereType<String>()
              .where((s) => s.isNotEmpty)
              .toSet()
              .join(', ');
        }
      }
      final result = await WeatherService.fetchWeather(lat: lat, lng: lng);
      if (!mounted || request != _request) return;
      if (result == null) {
        _failed = true;
      } else {
        _data = result;
        if (query != null) {
          _place = query;
          _searching = false;
          _preview = null;
        }
      }
    } catch (_) {
      if (mounted && request == _request) _failed = true;
    } finally {
      if (mounted && request == _request) setState(() => _loading = false);
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l = context.l10n;
    final ml = l.isMalayalam;
    final w = _data;
    final scene = resolveWeatherScene(w, _preview);
    final period = switch (_preview) {
      null => weatherPeriod(w),
      WeatherScene.morning => WeatherPeriod.morning,
      WeatherScene.evening => WeatherPeriod.evening,
      WeatherScene.night => WeatherPeriod.night,
      _ => WeatherPeriod.noon,
    };
    return Scaffold(
      backgroundColor: const Color(0xfff8f9f5),
      appBar: AppBar(
        systemOverlayStyle: SystemUiOverlayStyle.light,
        iconTheme: const IconThemeData(color: Colors.white),
        actionsIconTheme: const IconThemeData(color: Colors.white),
        foregroundColor: Colors.white,
        backgroundColor: const Color(0xff17291e),
        flexibleSpace: IgnorePointer(
            child: WeatherVideoBanner(
                scene: scene,
                period: period,
                header: true,
                child: const SizedBox.expand())),
        titleSpacing: 0,
        title: Text(ml ? 'കാലാവസ്ഥ' : 'Weather',
            maxLines: 1,
            style: const TextStyle(
                color: Colors.white,
                fontWeight: FontWeight.w800,
                fontSize: 18)),
        actions: [
          IconButton(
              icon: Icon(_searching ? Icons.close : Icons.search),
              tooltip: l.actionSearch,
              onPressed: () => setState(() => _searching = !_searching)),
          ValueListenableBuilder<bool>(
              valueListenable: TTSService.muteNotifier,
              builder: (_, muted, child) => IconButton.filled(
                  style: IconButton.styleFrom(
                      backgroundColor: const Color(0xffffc107),
                      foregroundColor: Colors.black87),
                  onPressed: TTSService.toggleMute,
                  icon: Icon(muted ? Icons.volume_off : Icons.volume_up,
                      size: 19))),
          IconButton(
              icon: const Icon(Icons.language),
              tooltip: ml ? 'English' : 'മലയാളം',
              onPressed: () => ref
                  .read(localeProvider.notifier)
                  .setLocale(Locale(ml ? 'en' : 'ml'))),
        ],
      ),
      body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(14, 16, 14, 28),
            children: [
              if (_searching)
                Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: VoiceTextField(
                        controller: _search,
                        hintText: l.actionSearch,
                        onVoiceSubmitted: (value) => _load(query: value.trim()),
                        onSubmitted: (value) {
                          if (value.trim().isNotEmpty) {
                            _load(query: value.trim());
                          }
                        })),
              if (_failed || (w != null && !w.isRecent(DateTime.now())))
                ListTile(
                    title: Text(l.weatherUnavailable),
                    subtitle: w == null
                        ? null
                        : Text(ml
                            ? 'മുമ്പ് ലഭിച്ച വിവരങ്ങൾ'
                            : 'Showing previous readings'),
                    trailing: IconButton(
                        icon: const Icon(Icons.refresh),
                        onPressed: () => _load(
                            query: _searching && _search.text.trim().isNotEmpty
                                ? _search.text.trim()
                                : null))),
              if (w == null && _loading)
                const Padding(
                    padding: EdgeInsets.all(48),
                    child: Center(child: CircularProgressIndicator())),
              if (w != null) ...[
                WeatherVideoBanner(
                    scene: scene, period: period, child: _hero(w, ml)),
                const SizedBox(height: 16),
                _forecast(w, ml),
                if (resolveHighestWeatherAlert(w, ml: ml) case final alert?)
                  ListTile(
                      leading: const Icon(Icons.info_outline),
                      title: Text(alert.spokenText),
                      subtitle: Text(alert.sourceLabel ?? '')),
                Padding(
                    padding: const EdgeInsets.all(10),
                    child: Text(l.weatherModelDisclaimer,
                        style: const TextStyle(
                            fontSize: 12, color: Color(0xff425749)))),
              ],
            ],
          )),
      bottomNavigationBar: BottomNavigationBar(
        type: BottomNavigationBarType.fixed,
        selectedItemColor: const Color(0xff17622e),
        unselectedItemColor: Colors.black54,
        selectedFontSize: 10,
        unselectedFontSize: 10,
        onTap: (index) {
          switch (index) {
            case 0:
              Navigator.maybePop(context);
              break;
            case 1:
              Navigator.push(context,
                  MaterialPageRoute(builder: (_) => const MarketScreen()));
              break;
            case 2:
              VoiceNavigationService.startListening(
                  context: context, ref: ref, currentScreenName: 'weather');
              break;
            case 3:
              if (w != null) {
                final now = DateTime.now();
                final days = w.upcoming(now);
                final alert = resolveHighestWeatherAlert(w, ml: ml, now: now);
                TTSService.speak(
                    [
                      if (alert != null) alert.spokenText,
                      if (!w.isRecent(now))
                        l.weatherUnavailable
                      else
                        '${weatherCondition(w.condition, ml)}. ${w.temperature} °C. ${l.weatherHumidity} ${w.humidity}%. ${l.weatherWind} ${w.windSpeedKmH} km/h.',
                      for (final day in days.take(2))
                        '${w.dayLabel(day, ml, now)}. ${day.rainSummary(ml)}',
                    ].join(' '),
                    language: ml ? 'ml' : 'en');
              }
              break;
            case 4:
              Navigator.push(context,
                  MaterialPageRoute(builder: (_) => const ProfileScreen()));
              break;
          }
        },
        items: [
          BottomNavigationBarItem(
              icon: const Icon(Icons.home_outlined), label: l.dashboardNavHome),
          BottomNavigationBarItem(
              icon: const Icon(Icons.currency_rupee),
              label: ml ? 'വിലകൾ' : 'Prices'),
          BottomNavigationBarItem(
              icon: const CircleAvatar(
                  radius: 19,
                  backgroundColor: Color(0xff17622e),
                  child: Icon(Icons.mic, color: Colors.white)),
              label: ml ? 'സംസാരിക്കുക' : 'Voice'),
          BottomNavigationBarItem(
              icon: const Icon(Icons.volume_up_outlined),
              label: ml ? 'കേൾക്കുക' : 'Listen'),
          BottomNavigationBarItem(
              icon: const Icon(Icons.person_outline),
              label: l.dashboardNavProfile),
        ],
      ),
    );
  }

  Widget _hero(WeatherData w, bool ml) {
    final place = _place?.isNotEmpty == true
        ? _place!
        : [w.district, w.state].where((s) => s.isNotEmpty).join(', ');
    final scenes = <WeatherScene?, String>{
      null: ml ? 'തത്സമയം' : 'Live',
      WeatherScene.sunny: ml ? 'വെയിൽ' : 'Sun',
      WeatherScene.morning: ml ? 'രാവിലെ' : 'Morning',
      WeatherScene.evening: ml ? 'വൈകുന്നേരം' : 'Evening',
      WeatherScene.rainy: ml ? 'മഴ' : 'Rain',
      WeatherScene.cloudy: ml ? 'മേഘം' : 'Clouds',
      WeatherScene.night: ml ? 'രാത്രി' : 'Night',
      WeatherScene.snowy: ml ? 'മഞ്ഞ്' : 'Snow',
    };
    return DefaultTextStyle(
        style:
            const TextStyle(color: Colors.white, fontWeight: FontWeight.w600),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('OPEN-METEO  ·  ${periodLabel(weatherPeriod(w), ml)}',
              style: const TextStyle(
                  color: Color(0xffa5f3d0),
                  fontSize: 13,
                  fontWeight: FontWeight.w800)),
          const SizedBox(height: 6),
          Wrap(
              spacing: 12,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text('${w.temperature.toStringAsFixed(1)}°C',
                    style: const TextStyle(
                        fontSize: 37,
                        fontWeight: FontWeight.w900,
                        letterSpacing: -1.4)),
                Text(weatherCondition(w.condition, ml),
                    style: const TextStyle(
                        fontSize: 17, fontWeight: FontWeight.w800)),
              ]),
          const SizedBox(height: 6),
          Text(
              [
                if (place.isNotEmpty) place,
                if (w.feelsLike != null)
                  '${ml ? 'അനുഭവപ്പെടുന്നത്' : 'Feels like'} ${w.feelsLike!.toStringAsFixed(1)}°C'
              ].join(' · '),
              style: const TextStyle(fontSize: 13)),
          if (w.updatedAt != null)
            Text(
                "${ml ? 'വിവരം ലഭിച്ച സമയം' : 'Weather reading'} · ${w.updatedAt!.toLocal().toString().substring(0, 16)}",
                style: const TextStyle(fontSize: 13)),
          if (w.latitude != null && w.longitude != null)
            Text(
                '${w.latitude!.toStringAsFixed(4)}, ${w.longitude!.toStringAsFixed(4)}',
                style: const TextStyle(color: Colors.white70, fontSize: 12)),
          const SizedBox(height: 14),
          LayoutBuilder(builder: (context, box) {
            final width = box.maxWidth < 250 ||
                    MediaQuery.textScalerOf(context).scale(14) > 20
                ? box.maxWidth
                : (box.maxWidth - 10) / 2;
            Widget metric(
                    IconData icon, String title, String value, Color tint) =>
                Container(
                    width: width,
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                        color: const Color(0xa7191b12),
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(color: Colors.white24)),
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(children: [
                            Icon(icon, color: tint, size: 16),
                            const SizedBox(width: 5),
                            Expanded(
                                child: Text(title,
                                    style:
                                        TextStyle(color: tint, fontSize: 12)))
                          ]),
                          const SizedBox(height: 6),
                          Text(value,
                              style: const TextStyle(
                                  fontSize: 16, fontWeight: FontWeight.w800)),
                        ]));
            return Wrap(spacing: 10, runSpacing: 10, children: [
              metric(Icons.water_drop_outlined, ml ? 'ഈർപ്പം' : 'Humidity',
                  '${w.humidity}%', const Color(0xffabe1ff)),
              metric(Icons.air, ml ? 'കാറ്റ്' : 'Wind',
                  '${w.windSpeedKmH.toStringAsFixed(1)} km/h', Colors.white),
              metric(
                  Icons.grass,
                  ml ? 'മണ്ണിലെ നനവ്' : 'Topsoil',
                  w.topsoilMoistureM3M3 == null
                      ? '—'
                      : '${w.topsoilMoistureM3M3!.toStringAsFixed(3)} m³/m³',
                  const Color(0xff9aefbe)),
              metric(
                  Icons.landscape_outlined,
                  ml ? 'ഉയരം' : 'Elevation',
                  w.elevation == null ? '—' : '${w.elevation!.round()} m',
                  const Color(0xffffdf84)),
            ]);
          }),
          const SizedBox(height: 10),
          if (_preview != null)
            Text(
                ml
                    ? 'വീഡിയോ പ്രിവ്യൂ · കാലാവസ്ഥാ വിവരങ്ങൾ തത്സമയം'
                    : 'Video preview · readings unchanged',
                style: const TextStyle(fontSize: 12)),
          SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                  children: scenes.entries
                      .map((entry) => Padding(
                          padding: const EdgeInsets.only(right: 7),
                          child: ChoiceChip(
                              label: Text(entry.value),
                              showCheckmark: false,
                              selected: _preview == entry.key,
                              selectedColor: Colors.white,
                              backgroundColor: Colors.black54,
                              side: const BorderSide(color: Colors.white24),
                              labelStyle: TextStyle(
                                  fontSize: 12,
                                  color: _preview == entry.key
                                      ? Colors.black
                                      : Colors.white),
                              onSelected: (_) =>
                                  setState(() => _preview = entry.key))))
                      .toList())),
        ]));
  }

  Widget _forecast(WeatherData w, bool ml) {
    final now = DateTime.now();
    final days = w.upcoming(now);
    return Container(
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(22),
            border: Border.all(color: const Color(0xffe1e7df))),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(ml ? 'കാലാവസ്ഥാ പ്രവചനം' : 'Forecast',
              style: const TextStyle(
                  color: Color(0xff172c20),
                  fontSize: 17,
                  fontWeight: FontWeight.bold)),
          const SizedBox(height: 10),
          if (days.isEmpty)
            Text(ml ? 'പ്രവചനം ലഭ്യമല്ല' : 'Forecast unavailable'),
          SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                  children: days
                      .map((day) => Container(
                          width: 153,
                          margin: const EdgeInsets.only(right: 10),
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                              color: const Color(0xfff8faf7),
                              border:
                                  Border.all(color: const Color(0xffe3e7e0)),
                              borderRadius: BorderRadius.circular(16)),
                          child: DefaultTextStyle(
                              style: const TextStyle(
                                  color: Color(0xff1a3025), fontSize: 13),
                              child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(w.dayLabel(day, ml, now),
                                        style: const TextStyle(
                                            fontWeight: FontWeight.bold)),
                                    const SizedBox(height: 6),
                                    Text(weatherCondition(day.condition, ml)),
                                    Text(
                                        '${day.maxTemp.round()}° / ${day.minTemp.round()}°',
                                        style: const TextStyle(
                                            fontSize: 17,
                                            fontWeight: FontWeight.w800)),
                                    Text(day.rainSummary(ml),
                                        style: const TextStyle(
                                            color: Color(0xff176594))),
                                  ]))))
                      .toList())),
          const SizedBox(height: 10),
          if (w.isRecent(now))
            Text(
                '${ml ? 'ഇപ്പോഴത്തെ മഴ' : 'Rain now'} · ${w.rainfallMm.toStringAsFixed(1)} mm',
                style: const TextStyle(color: Color(0xff176594))),
        ]));
  }
}

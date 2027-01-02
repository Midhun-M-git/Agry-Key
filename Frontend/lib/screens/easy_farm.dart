import 'dart:async';
import 'package:flutter/material.dart';
import 'package:geocoding/geocoding.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/app_state.dart';
import '../models/weather.dart';
import '../services/weather_service.dart';
import '../utils/seasonal_fit.dart';
import '../utils/indic_digits.dart';
import '../widgets/crop_picture.dart';
import '../utils/district_output_cost.dart';
import '../core/locale_provider.dart';
import '../services/farm_location.dart';
import '../services/api_service.dart';
import '../services/guest_plot.dart';
import '../widgets/field_banner.dart';

import 'farm_map_measurement_screen.dart';
import '../services/market_service.dart';
import '../services/farm_reference.dart';
import '../services/tts_service.dart';
import '../services/update_service.dart';
import '../utils/crop_planning.dart';
import '../utils/crop_scenario.dart'
    show Quote, savedPlotQuotes, mergePlotQuotes;
import '../utils/district_reference.dart';
import '../utils/extra_income.dart';
import '../utils/plot_dialogue.dart';
import '../utils/plot_outlook.dart';
import '../widgets/google_farm_button.dart';
import '../widgets/market_directory.dart';
import '../widgets/extra_income_card.dart';
import '../widgets/crop_options.dart';
import 'ai_assistant_screen.dart';
import 'market_screen.dart';

const _ink = Color(0xff103f31);
const _paper = Color(0xfff7faf4);
String _districtName(String name, bool ml) =>
    ml ? MarketDirectory.kerala[name] ?? name : name;

class EasyFarm extends ConsumerStatefulWidget {
  final VoidCallback? openPhone;
  final String? plotDistrict;
  final double? plotAcres;
  const EasyFarm({super.key, required this.openPhone})
      : plotDistrict = null,
        plotAcres = null;
  const EasyFarm.fromPlot(
      {super.key, required this.plotDistrict, required this.plotAcres})
      : openPhone = null;
  @override
  ConsumerState<EasyFarm> createState() => _EasyFarmState();
}

class _EasyFarmState extends ConsumerState<EasyFarm> {
  GuestPlot? saved;

  Future<void> _reload() async {
    if (widget.openPhone == null) return;
    final plot = await GuestPlot.load();
    if (mounted) setState(() => saved = plot);
  }

  @override
  void initState() {
    super.initState();
    _reload();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      if (widget.openPhone != null) UpdateService.checkForUpdate(context);
      if (!TTSService.isMuted) _help();
    });
  }

  void _help() {
    final ml = ref.read(localeProvider).languageCode == 'ml';
    final first = widget.openPhone == null || saved != null
        ? (ml
            ? 'വിള നോക്കാൻ മഞ്ഞ ബട്ടൺ അമർത്തൂ.'
            : 'Tap yellow for your plot’s crop options.')
        : (ml
            ? 'കൃഷിയിടം അളക്കാൻ മഞ്ഞ ബട്ടൺ അമർത്തൂ.'
            : 'Tap yellow to mark your plot.');
    TTSService.speak(
        [
          first,
          ml
              ? 'നട്ട വിളയിൽ നിന്ന് കൂടുതൽ വരുമാനത്തിന് ട്രാക്ടർ അമർത്തൂ. വില അറിയാൻ രൂപ ചിഹ്നം അമർത്തൂ.'
              : 'Tap the tractor for more income from a planted crop. Tap the rupee sign for prices.'
        ].join(' '),
        language: ml ? 'ml' : 'en');
  }

  @override
  Widget build(BuildContext context) {
    final ml = ref.watch(localeProvider).languageCode == 'ml';
    String t(String en, String mal) => ml ? mal : en;
    final guest = widget.openPhone != null;
    final plot = saved;
    final location = plot?.district ?? widget.plotDistrict;
    final acres = plot?.acres ?? widget.plotAcres;
    Future<void> open(Widget page) async {
      TTSService.stop();
      await Navigator.push(context, MaterialPageRoute(builder: (_) => page));
      if (mounted) await _reload();
    }

    final plan = QuickPlot(
        plotDistrict: widget.plotDistrict, plotAcres: widget.plotAcres);
    Widget action(String key, IconData icon, Color tint, String title,
            String detail, Widget page) =>
        Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Material(
                color: Colors.white,
                shape: RoundedRectangleBorder(
                    side: const BorderSide(color: Color(0xffdce6dd)),
                    borderRadius: BorderRadius.circular(18)),
                child: InkWell(
                    key: ValueKey(key),
                    borderRadius: BorderRadius.circular(18),
                    onTap: () => open(page),
                    onLongPress: () => TTSService.speak('$title. $detail',
                        language: ml ? 'ml' : 'en'),
                    child: Padding(
                        padding: const EdgeInsets.all(13),
                        child: Row(children: [
                          CircleAvatar(
                              radius: 24,
                              backgroundColor: tint,
                              child: Icon(icon, size: 27, color: _ink)),
                          const SizedBox(width: 13),
                          Expanded(
                              child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                Text(title,
                                    style: const TextStyle(
                                        fontSize: 17,
                                        fontWeight: FontWeight.w800,
                                        color: _ink)),
                                Text(detail,
                                    style: const TextStyle(
                                        fontSize: 14, color: Color(0xff496354)))
                              ])),
                          const Icon(Icons.chevron_right_rounded, color: _ink)
                        ])))));
    return Scaffold(
        backgroundColor: _paper,
        body: SafeArea(
            child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 530),
                    child: SingleChildScrollView(
                        padding: const EdgeInsets.fromLTRB(16, 10, 16, 22),
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Row(children: [
                                if (!guest)
                                  const BackButton(color: _ink)
                                else
                                  ClipRRect(
                                      borderRadius: BorderRadius.circular(11),
                                      child: Image.asset(
                                          'assets/images/logo.png',
                                          width: 38,
                                          height: 38)),
                                const SizedBox(width: 9),
                                const Expanded(
                                    child: Text('Agry-Key',
                                        style: TextStyle(
                                            fontSize: 21,
                                            fontWeight: FontWeight.w900,
                                            color: _ink,
                                            letterSpacing: -.6))),
                                TextButton(
                                    onPressed: () {
                                      TTSService.stop();
                                      ref
                                          .read(localeProvider.notifier)
                                          .setLocale(Locale(ml ? 'en' : 'ml'));
                                    },
                                    child: Text(ml ? 'English' : 'മലയാളം',
                                        style: const TextStyle(color: _ink))),
                                IconButton.filled(
                                    tooltip: t('Hear the options', 'കേൾക്കാം'),
                                    onPressed: _help,
                                    style: IconButton.styleFrom(
                                        backgroundColor: _ink,
                                        foregroundColor: Colors.white,
                                        minimumSize: const Size.square(48)),
                                    icon: const Icon(Icons.volume_up_rounded))
                              ]),
                              const SizedBox(height: 15),
                              FieldBanner(
                                  ml: ml,
                                  plot: plot,
                                  area: acres,
                                  guest: guest,
                                  district: location == null
                                      ? null
                                      : _districtName(location, ml),
                                  onPrimary: () => open(guest
                                      ? (plot == null
                                          ? const QuickPlot(mapFirst: true)
                                          : QuickPlot(savedPlot: plot))
                                      : plan),
                                  onMap: () =>
                                      open(const QuickPlot(mapFirst: true))),
                              const SizedBox(height: 15),
                              if (guest)
                                action(
                                    'guest-plan',
                                    Icons.grass_rounded,
                                    const Color(0xffdef5c4),
                                    plot == null
                                        ? t('What should I grow?',
                                            'എന്ത് നടാം?')
                                        : t('Compare another area',
                                            'മറ്റൊരു സ്ഥലത്ത് എന്ത് നടാം?'),
                                    t('Kerala · compare without a map',
                                        'കേരളം · മാപ്പില്ലാതെ നോക്കാം'),
                                    plan),
                              action(
                                  'guest-grow',
                                  Icons.agriculture_outlined,
                                  const Color(0xffffedbf),
                                  t('Already growing', 'വിള നട്ടിട്ടുണ്ട്'),
                                  t('Find extra income',
                                      'കൂടുതൽ വരുമാനം നേടാം'),
                                  QuickPlot(
                                      growing: true,
                                      plotDistrict: widget.plotDistrict,
                                      savedPlot: plot)),
                              action(
                                  'guest-prices',
                                  Icons.currency_rupee_rounded,
                                  const Color(0xffd0eee9),
                                  t('Market prices', 'വിപണി വില'),
                                  t('Compare nearby markets',
                                      'ചന്തകളിലെ വില നോക്കാം'),
                                  MarketScreen(
                                      report: keralaDistricts.contains(location)
                                          ? ReportingDistrict(
                                              'Kerala', location!, '', 0, 0)
                                          : null)),
                              if (guest) ...[
                                TextButton.icon(
                                    onPressed: () {
                                      TTSService.stop();
                                      widget.openPhone!();
                                    },
                                    icon: const Icon(Icons.person_outline),
                                    label: Text(
                                        t('Open my saved farm by phone',
                                            'ഫോൺ വഴി എന്റെ കൃഷിയിടം തുറക്കാം'),
                                        textAlign: TextAlign.center)),
                                const GoogleFarmButton()
                              ]
                            ]))))));
  }
}

class QuickPlot extends StatefulWidget {
  final bool growing;
  final bool mapFirst;
  final GuestPlot? savedPlot;
  final String? plotDistrict;
  final double? plotAcres;
  final Future<WeatherData?> Function({double? lat, double? lng}) fetchWeather;
  const QuickPlot(
      {super.key,
      this.growing = false,
      this.mapFirst = false,
      this.savedPlot,
      this.plotDistrict,
      this.plotAcres,
      this.fetchWeather = WeatherService.fetchWeather});
  @override
  State<QuickPlot> createState() => _QuickPlotState();
}

class _QuickPlotState extends State<QuickPlot> {
  final _options = GlobalKey<CropOptionsState>();
  static const _pref = 'guest_kerala_district';
  // Representative towns from GeoNames via https://open-meteo.com/en/docs/geocoding-api.
  // Never infer a plot location from these points.
  static const towns = {
    'Palakkad': (10.77319, 76.65366),
    'Thrissur': (10.51667, 76.21667),
    'Ernakulam': (9.93988, 76.26022),
    'Malappuram': (11.04199, 76.08154),
    'Kozhikode': (11.24802, 75.7804),
    'Wayanad': (11.8032, 76.00451),
    'Kannur': (11.86752, 75.35763),
    'Kasaragod': (12.49838, 74.98959),
    'Idukki': (9.85, 76.96667),
    'Kottayam': (9.58692, 76.52132),
    'Alappuzha': (9.49004, 76.3264),
    'Pathanamthitta': (9.26667, 76.78333),
    'Kollam': (8.88113, 76.58469),
    'Thiruvananthapuram': (8.4855, 76.94924)
  };
  WeatherData? weather;
  int revision = 0;
  bool checking = false;
  String town(String d) => switch (d) {
        'Wayanad' => t('Mananthavady', 'മാനന്തവാടി'),
        'Ernakulam' => t('Kochi', 'കൊച്ചി'),
        _ => _districtName(d, ml)
      };
  Future<void> _weather(String d, int request) async {
    final plot = boundary;
    final coord =
        plot == null ? towns[d] : (plot.center.latitude, plot.center.longitude);
    WeatherData? data;
    try {
      if (coord != null) {
        data = await widget.fetchWeather(lat: coord.$1, lng: coord.$2);
      }
    } catch (_) {/* Use the separate historical comparison. */}
    if (!mounted || revision != request || d != district) return;
    setState(() {
      weather = data;
      checking = false;
    });
  }

  String? district, planted;
  bool? water;
  double acres = 1;
  Map<String, Quote> quotes = {};
  bool ml = false;
  String t(String en, String mal) => ml ? mal : en;
  void say(String words) {
    TTSService.speak(words, language: ml ? 'ml' : 'en');
  }

  @override
  void initState() {
    super.initState();
    final measured = widget.plotAcres;
    if (measured != null && measured.isFinite && measured >= 0.01) {
      acres = double.parse(measured.toStringAsFixed(2));
    }
    final previous = widget.savedPlot;
    if (previous != null) {
      boundary = previous;
      acres = previous.acres;
      water = previous.irrigation;
      final region = previous.district;
      if (region != null) {
        _choose(region);
      } else {
        locating = true;
        _locate(previous, ++mapRevision);
      }
    } else if (widget.mapFirst) {
      locating = true;
      WidgetsBinding.instance.addPostFrameCallback((_) => _map(first: true));
    } else {
      _restore();
    }
  }

  bool locating = false, outside = false;
  GuestPlot? boundary;
  int mapRevision = 0;
  Future<void> _map({bool first = false}) async {
    final ticket = ++mapRevision;
    final saved = await GuestPlot.load();
    if (!mounted || ticket != mapRevision) return;
    final vertices = saved?.vertices;
    say(t('Find your field. Tap each corner, then the green tick.',
        'കൃഷിയിടം കണ്ടെത്തൂ. ഓരോ മൂലയിലും തൊട്ട ശേഷം പച്ച അടയാളം അമർത്തൂ.'));
    final result = await Navigator.push<FarmMapMeasurementResult>(
        context,
        MaterialPageRoute(
            builder: (_) => FarmMapMeasurementScreen(
                guest: true,
                initialVertices: vertices,
                locationLabel: t('On this phone', 'ഈ ഫോണിൽ'))));
    if (!mounted) return;
    TTSService.stop();
    if (result == null) {
      if (first) Navigator.pop(context);
      return;
    }
    final updated = await GuestPlot.load();
    if (!mounted || ticket != mapRevision) return;
    if (updated == null) {
      setState(() => locating = false);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(t('Please mark your plot again.',
              'കൃഷിയിടം വീണ്ടും അടയാളപ്പെടുത്തൂ.'))));
      return;
    }
    setState(() {
      revision++;
      locating = true;
      district = null;
      outside = false;
      water = null;
      weather = null;
      quotes = {};
      boundary = updated;
      acres = updated.acres;
    });
    await _locate(updated, ticket);
  }

  Future<void> _locate(GuestPlot result, int ticket) async {
    String? found;
    bool out = false;
    void resolve(String? region, String? districtName) {
      final state = region?.trim().toLowerCase() ?? '';
      if (state.isEmpty) return;
      out = !const {'kerala', 'keralam', 'കേരളം'}.contains(state);
      if (out) return;
      final name = districtName
          ?.trim()
          .toLowerCase()
          .replaceFirst(RegExp(r' (district|ജില്ല)$'), '');
      found = keralaDistricts
          .where((d) =>
              d.toLowerCase() == name || MarketDirectory.kerala[d] == name)
          .firstOrNull;
    }

    try {
      final places = await placemarkFromCoordinates(
              result.center.latitude, result.center.longitude)
          .timeout(const Duration(seconds: 3));
      for (final place in places) {
        resolve(place.administrativeArea, place.subAdministrativeArea);
        if (found != null || out) break;
      }
    } catch (_) {/* Android may have no geocoder or network. */}
    if (!mounted || ticket != mapRevision) return;
    if (found == null && !out) {
      try {
        final address = await ApiService.reverseGeocode(
                latitude: result.center.latitude,
                longitude: result.center.longitude)
            .timeout(const Duration(seconds: 4));
        if (address['is_fallback'] != true) {
          resolve(
              address['state']?.toString(), address['district']?.toString());
        }
      } catch (_) {/* Ask for the district, never substitute a saved town. */}
    }
    if (!mounted || ticket != mapRevision) return;
    setState(() {
      locating = false;
      outside = out;
    });
    if (found != null) _choose(found!, remember: true);
    if (widget.growing) return;
    final prompt = out
        ? t('Crop comparison covers Kerala.', 'വിള താരതമ്യം കേരളത്തിൽ മാത്രം.')
        : found == null
            ? t('Which district?', 'ഏത് ജില്ല?')
            : t('Can you irrigate if it stays dry?',
                'മഴയില്ലെങ്കിൽ നനയ്ക്കാനാകുമോ?');
    say('$measured. $prompt');
  }

  String get measured => acres < 1
      ? '${(acres * 100).toStringAsFixed(2)} ${t("cents", "സെന്റ്")}'
      : '${acres.toStringAsFixed(2)} ${t("acres", "ഏക്കർ")}';

  Future<void> _restore() async {
    final prefs = await SharedPreferences.getInstance();
    final saved = widget.plotDistrict ?? prefs.getString(_pref);
    if (mounted &&
        district == null &&
        saved != null &&
        keralaDistricts.contains(saved)) {
      _choose(saved);
    }
  }

  void _choose(String d, {bool remember = false}) {
    if (remember) unawaited(boundary?.remember(d));
    if (!mounted) return;
    setState(() {
      district = d;
      quotes = {};
      weather = null;
      checking = true;
    });
    unawaited(_weather(d, ++revision));
    _load(d);
  }

  Future<void> _load(String d) async {
    final prefs = await SharedPreferences.getInstance();
    if (!mounted || d != district) return;
    if (widget.plotDistrict == null && boundary == null) {
      await prefs.setString(_pref, d);
    }
    for (final refresh in [false, true]) {
      if (!mounted || district != d) return;
      if (refresh) await const MarketService().warmDistrict('Kerala', d);
      final saved = await DistrictPriceCache.read('Kerala', d, '');
      if (!mounted || district != d) return;
      setState(() => quotes = savedPlotQuotes(saved, d, DateTime.now()));
    }
  }

  @override
  void dispose() {
    TTSService.stop();
    super.dispose();
  }

  List<ExtraIdea> get extras => extraIdeas(
      crop: planted ?? '',
      ml: ml,
      irrigation: water,
      hasCattle: false,
      now: DateTime.now());
  void market(String crop) {
    TTSService.stop();
    Navigator.push(
        context,
        MaterialPageRoute(
            builder: (_) => MarketScreen(
                initialCrop: crop,
                report: district == null
                    ? null
                    : ReportingDistrict('Kerala', district!, '', 0, 0))));
  }

  String? _rain([int? day]) {
    if (weather?.isRecent(DateTime.now()) != true || district == null) {
      return null;
    }
    final info = plotRain(weather, DateTime.now(), ml,
        cached: false, planted: planted != null, dayOffset: day);
    return info == null || boundary != null
        ? info
        : '${town(district!)}. $info';
  }

  Future<String?> _quote(String crop, {bool online = false}) async {
    final region = district;
    if (region == null || !mounted) return null;
    final commodity = marketCropQuery(crop);
    final saved = DistrictPriceCache.read('Kerala', region, commodity);
    List<MarketPrice> fresh = const [];
    if (online) {
      try {
        fresh = await const MarketService()
            .fetchMandiPrices(region, commodity, state: 'Kerala')
            .timeout(const Duration(milliseconds: 3500));
      } on MarketServiceException {
        /* Read the dated cache. */
      } on TimeoutException {/* Read the dated cache. */}
    }
    final records = [...fresh, ...await saved];
    if (!mounted || region != district) return null;
    return localMarketReply(
        records, commodity, 'Kerala', region, ml, DateTime.now());
  }

  void talk([ExtraKind? kind]) {
    TTSService.stop();
    final d = district;
    final dialogue = PlotDialogue(() {
      final o = _options.currentState;
      return (
        planted: planted,
        suggested: o?.suggestedCrop,
        summary: o?.summaryForHome ?? '',
        rain: _rain(),
        price: null,
        reason: o?.suggestedReason
      );
    }, ml,
        dayRain: (day) => _rain(day),
        savedQuote: (crop) => _quote(crop),
        quote: (crop) => _quote(crop, online: true),
        support: (crop) => d == null
            ? null
            : SupportPrice.lookup(
                'Kerala', marketCropQuery(crop), DateTime.now()),
        openingExtra: kind,
        extraIdeas: () => extras,
        offer: (price) => _options.currentState?.checkOffer(price),
        canCheckOffer: () => _options.currentState?.canCheckOffer == true,
        costs: () => _options.currentState?.costAdvice,
        survey: (id) => _options.currentState?.surveyFor(id),
        options: () => (
              alternative: _options.currentState?.alternative,
              profit: _options.currentState?.profitAdvice
            ));
    Navigator.push(
        context,
        MaterialPageRoute(
            builder: (_) => AIAssistantScreen(
                startOffline: true,
                voiceFirst: true,
                startReview: true,
                plotDialogue: dialogue,
                plantedCrop: planted,
                voiceLocation: LocationState(
                    state: d == null ? '' : 'Kerala', district: d ?? ''))));
  }

  Widget _history(Map plan, String d) {
    // A comparison of recorded costs and output only. Do not create a
    // screened recommendation or imply that a field passed a weather test.
    final details = plan['telemetry']['seasonal_details'] as Map;
    final lines = <String>[];
    for (final id in details.keys.whereType<String>()) {
      final profile = seasonalProfiles[id];
      if (profile == null ||
          (profile.irrigation && water != true) ||
          acres * 0.40468564224 < profile.hectares) {
        continue;
      }
      final key = id == 'paddy' ? details[id]['window'] : id;
      final pair = districtOutputCost[key]?[d];
      final name = cropLabel(id, ml);
      if (pair == null) {
        lines.add(t('$name • ask two buyers for prices.',
            '$name • രണ്ടു പേരോട് വില ചോദിക്കൂ.'));
        continue;
      }
      final net = ((pair.$1 - pair.$2) * acres * 0.40468564224).round();
      final result = net < 0
          ? t('₹${-net} loss', '₹${-net} നഷ്ടം')
          : t('₹$net left', '₹$net മിച്ചം');
      lines.add('$name • $result');
    }
    final title = t('2023–24 district results after costs',
        '2023–24 ജില്ലാ കണക്ക് • ചെലവ് കഴിഞ്ഞ്');
    final next = t('Check the weather and soil before choosing.',
        'തിരഞ്ഞെടുക്കും മുമ്പ് കാലാവസ്ഥയും മണ്ണും പരിശോധിക്കൂ.');
    return Column(
        key: const Key('guest-history'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (lines.isNotEmpty) ...[
            Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
            for (final line in lines) Text(line),
          ],
          Text(next),
          TextButton.icon(
              icon: const Icon(Icons.volume_up),
              label: Text(t('Listen', 'കേൾക്കാം')),
              onPressed: () => say(
                  [if (lines.isNotEmpty) title, ...lines, next].join('. '))),
          OutlinedButton.icon(
              icon: const Icon(Icons.storefront),
              label: Text(t('Check prices', 'വിപണി വില')),
              onPressed: () => market(''))
        ]);
  }

  static const sizes = [0.25, 0.5, 1.0, 2.0, 5.0];
  String _areaLabel(double size) {
    if (size < 1) return '${(size * 100).round()} ${t("cents", "സെന്റ്")}';
    final amount =
        size == size.round() ? size.round().toString() : size.toString();
    return '$amount ${t(size == 1 ? "acre" : "acres", "ഏക്കർ")}';
  }

  Future<void> _customArea() async {
    String value = '';
    bool cents = false, invalid = false;
    final area = await showDialog<double>(
        context: context,
        builder: (dialog) => StatefulBuilder(
            builder: (_, change) => AlertDialog(
                    scrollable: true,
                    title: Text(t('How much land?', 'എത്ര സ്ഥലമുണ്ട്?')),
                    content: Column(mainAxisSize: MainAxisSize.min, children: [
                      Wrap(spacing: 8, children: [
                        for (final c in [false, true])
                          ChoiceChip(
                              label: Text(c
                                  ? t('Cents', 'സെന്റ്')
                                  : t('Acres', 'ഏക്കർ')),
                              selected: cents == c,
                              onSelected: (_) => change(() {
                                    cents = c;
                                    invalid = false;
                                  }))
                      ]),
                      TextField(
                          autofocus: true,
                          keyboardType: const TextInputType.numberWithOptions(
                              decimal: true),
                          onChanged: (text) =>
                              value = normalizeIndicDigits(text.trim()),
                          decoration: InputDecoration(
                              hintText: cents ? '75' : '2.13',
                              errorText: invalid
                                  ? t('Check the area', 'വിസ്തീർണം പരിശോധിക്കൂ')
                                  : null))
                    ]),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.pop(dialog),
                          child: Text(t('Cancel', 'വേണ്ട'))),
                      FilledButton(
                          key: const Key('apply-area'),
                          onPressed: () {
                            final number = double.tryParse(value);
                            if (number == null ||
                                !RegExp(cents ? r'^\d+$' : r'^\d*\.?\d{0,2}$')
                                    .hasMatch(value) ||
                                number <= 0 ||
                                number > (cents ? 1000000 : 10000)) {
                              change(() => invalid = true);
                              return;
                            }
                            Navigator.pop(
                                dialog, cents ? number / 100 : number);
                          },
                          child: Text(t('Use area', 'തിരഞ്ഞെടുക്കൂ')))
                    ])));
    if (area == null || !mounted) return;
    setState(() => acres = area);
    say(_areaLabel(area));
  }

  int preview = 0;
  Widget _districtPreview() {
    final district = keralaDistricts.elementAt(preview);
    final name = _districtName(district, ml);
    void step(int delta) {
      setState(() => preview = (preview + delta) % keralaDistricts.length);
      say(_districtName(keralaDistricts.elementAt(preview), ml));
    }

    return Row(children: [
      IconButton(
          tooltip: t('Previous', 'മുമ്പത്തെ ജില്ല'),
          onPressed: () => step(-1),
          icon: const Icon(Icons.arrow_back)),
      Expanded(
          child: TextButton.icon(
              onPressed: () => say(name),
              icon: const Icon(Icons.volume_up),
              label: Text(name))),
      IconButton(
          key: const Key('next-district'),
          tooltip: t('Next', 'അടുത്ത ജില്ല'),
          onPressed: () => step(1),
          icon: const Icon(Icons.arrow_forward)),
      IconButton.filled(
          key: const Key('use-district'),
          tooltip: t('Choose district', 'ജില്ല തിരഞ്ഞെടുക്കൂ'),
          onPressed: () {
            _choose(district, remember: true);
            say(name);
          },
          icon: const Icon(Icons.check))
    ]);
  }

  Widget _cropPicker() => LayoutBuilder(builder: (context, box) {
        final columns = MediaQuery.textScalerOf(context).scale(14) > 18 ||
                box.maxWidth < 300
            ? 2
            : 3;
        final width = (box.maxWidth - 8 * (columns - 1)) / columns;
        return Wrap(spacing: 8, runSpacing: 8, children: [
          for (final id in const [
            'banana',
            'paddy',
            'ginger',
            'groundnut',
            'tapioca',
            'coconut'
          ])
            Semantics(
                selected: planted == id,
                button: true,
                child: Material(
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(16),
                        side: BorderSide(
                            color:
                                planted == id ? _ink : const Color(0xffd8e4da),
                            width: planted == id ? 2 : 1)),
                    color:
                        planted == id ? const Color(0xffdef5c4) : Colors.white,
                    child: InkWell(
                        key: ValueKey('plant-$id'),
                        borderRadius: BorderRadius.circular(16),
                        onTap: () {
                          setState(() {
                            if (planted != id) water = boundary?.irrigation;
                            planted = id;
                          });
                          say('${cropLabel(id, ml)}. ${sellingStep(id, ml)}');
                        },
                        child: SizedBox(
                            width: width,
                            child: Padding(
                                padding: const EdgeInsets.symmetric(
                                    vertical: 10, horizontal: 2),
                                child: Column(children: [
                                  CustomPaint(
                                      size: const Size.square(48),
                                      painter: CropPicture(id)),
                                  Text(cropLabel(id, ml),
                                      textAlign: TextAlign.center,
                                      style: const TextStyle(
                                          fontWeight: FontWeight.w700,
                                          color: _ink))
                                ]))))))
        ]);
      });

  Widget _water() {
    final prompt =
        t('Can you irrigate if it stays dry?', 'മഴയില്ലെങ്കിൽ നനയ്ക്കാനാകുമോ?');
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      question(prompt),
      IntrinsicHeight(
          child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        for (final choice in [true, false]) ...[
          if (!choice) const SizedBox(width: 10),
          Expanded(
              child: Semantics(
                  selected: choice == water,
                  child: FilledButton(
                      key: ValueKey('water-$choice'),
                      style: FilledButton.styleFrom(
                          minimumSize: const Size(0, 52),
                          padding: const EdgeInsets.symmetric(
                              horizontal: 8, vertical: 10),
                          backgroundColor:
                              choice == water ? _ink : Colors.white,
                          foregroundColor:
                              choice == water ? Colors.white : _ink,
                          shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(15),
                              side: BorderSide(
                                  color: choice == water
                                      ? _ink
                                      : const Color(0xffc4d5c8)))),
                      onPressed: () {
                        setState(() => water = choice);
                        if (boundary != null && district != null) {
                          unawaited(
                              boundary!.remember(district!, water: choice));
                        }
                      },
                      child: Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            Icon(
                                choice
                                    ? Icons.water_drop_rounded
                                    : Icons.water_drop_outlined,
                                size: 21),
                            const SizedBox(width: 6),
                            Flexible(
                                child: Text(
                                    choice
                                        ? t('Yes', 'കഴിയും')
                                        : t('No', 'കഴിയില്ല'),
                                    style: const TextStyle(
                                        fontWeight: FontWeight.w700,
                                        fontSize: 16))),
                            if (choice == water)
                              const Padding(
                                  padding: EdgeInsets.only(left: 5),
                                  child: Icon(Icons.check_circle, size: 18))
                          ]))))
        ]
      ])),
    ]);
  }

  Widget question(String title) => Row(children: [
        Expanded(
            child: Text(title,
                style: const TextStyle(
                    fontSize: 19, fontWeight: FontWeight.w700, color: _ink))),
        IconButton(
            tooltip: t('Listen', 'കേൾക്കാം'),
            icon: const Icon(Icons.volume_up_outlined, color: _ink),
            onPressed: () => say(title))
      ]);
  @override
  Widget build(BuildContext context) {
    ml = Localizations.localeOf(context).languageCode == 'ml';
    final d = district;
    final crop = planted;
    final now = MarketPrice.indiaTime(DateTime.now());
    final temp =
        weather?.isRecent(DateTime.now()) == true ? weather?.temperature : null;
    // No plot creation or training uploads. Weather and district lookup
    // can use the centroid, while the guest polygon stays on this device.
    final plan = planningStatus(
        {'irrigation': water, 'plot_id': -1, 'plot_district': d},
        state: 'Kerala', acres: acres, month: now.month, temperature: temp);
    if (d != null) {
      addDistrictReference(plan, d, -1);
      mergePlotQuotes(plan, d, quotes);
    }
    return Scaffold(
        backgroundColor: _paper,
        appBar: AppBar(
            backgroundColor: _ink,
            foregroundColor: Colors.white,
            title: Text(widget.growing
                ? t('My crop', 'എന്റെ വിള')
                : t('Choose a crop', 'വിള തിരഞ്ഞെടുക്കാം'))),
        body: SafeArea(
            child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 530),
                    child: SingleChildScrollView(
                        padding: const EdgeInsets.all(18),
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              if (widget.growing) ...[
                                if (d != null)
                                  Text([
                                    _districtName(d, ml),
                                    if (boundary != null) measured
                                  ].join(' · ')),
                                question(t(
                                    'What did you plant?', 'എന്താണ് നട്ടത്?')),
                                _cropPicker(),
                              ] else ...[
                                if (boundary != null)
                                  Material(
                                      color: _ink,
                                      borderRadius: BorderRadius.circular(18),
                                      child: InkWell(
                                          key: const Key('mapped-area'),
                                          borderRadius:
                                              BorderRadius.circular(18),
                                          onTap: locating ? null : () => _map(),
                                          child: Padding(
                                              padding: const EdgeInsets.all(15),
                                              child: Row(children: [
                                                const Icon(Icons.map_outlined,
                                                    color: Color(0xffffda69),
                                                    size: 30),
                                                const SizedBox(width: 12),
                                                Expanded(
                                                    child: Column(
                                                        crossAxisAlignment:
                                                            CrossAxisAlignment
                                                                .start,
                                                        children: [
                                                      Text(
                                                          t('My plot',
                                                              'കൃഷിയിടം'),
                                                          style: const TextStyle(
                                                              color: Colors
                                                                  .white70)),
                                                      Text(measured,
                                                          style: const TextStyle(
                                                              color:
                                                                  Colors.white,
                                                              fontSize: 21,
                                                              fontWeight:
                                                                  FontWeight
                                                                      .w800))
                                                    ])),
                                                const Icon(Icons.edit_outlined,
                                                    color: Colors.white)
                                              ])))),
                                if (locating) ...[
                                  const LinearProgressIndicator(),
                                  const SizedBox(height: 12),
                                  Text(
                                      t('Finding your district…',
                                          'ജില്ല കണ്ടെത്തുന്നു…'),
                                      textAlign: TextAlign.center),
                                  TextButton.icon(
                                      onPressed: () {
                                        setState(() {
                                          mapRevision++;
                                          locating = false;
                                        });
                                      },
                                      icon: const Icon(
                                          Icons.location_on_outlined),
                                      label: Text(t('Choose district',
                                          'ജില്ല തിരഞ്ഞെടുക്കൂ')))
                                ] else if (outside) ...[
                                  Text(t(
                                      'Crop comparison covers Kerala. You can check prices across India.',
                                      'വിള താരതമ്യം കേരളത്തിൽ മാത്രം. ഇന്ത്യയിലെ വിപണി വില പരിശോധിക്കാം.')),
                                ] else ...[
                                  if (d == null)
                                    question(t('Which Kerala district?',
                                        'കേരളത്തിൽ ഏത് ജില്ല?')),
                                  if (d == null) ...[
                                    _districtPreview(),
                                    Wrap(spacing: 7, runSpacing: 6, children: [
                                      for (final name in keralaDistricts)
                                        ActionChip(
                                            key: ValueKey('district-$name'),
                                            label:
                                                Text(_districtName(name, ml)),
                                            onPressed: () {
                                              _choose(name, remember: true);
                                              say(_districtName(name, ml));
                                            })
                                    ])
                                  ] else ...[
                                    TextButton.icon(
                                        onPressed: () => setState(() {
                                              revision++;
                                              weather = null;
                                              checking = false;
                                              district = null;
                                              water = null;
                                              quotes = {};
                                            }),
                                        icon: const Icon(
                                            Icons.location_on_outlined),
                                        label: Text(_districtName(d, ml))),
                                    if (boundary == null) ...[
                                      question(t('How much land?',
                                          'എത്ര സ്ഥലമുണ്ട്?')),
                                      Wrap(spacing: 7, children: [
                                        for (final size in sizes)
                                          ChoiceChip(
                                              selected: acres == size,
                                              label: Text(_areaLabel(size)),
                                              onSelected: (_) {
                                                setState(() => acres = size);
                                                say(_areaLabel(size));
                                              }),
                                        ActionChip(
                                            key: const Key('custom-area'),
                                            avatar:
                                                const Icon(Icons.edit_outlined),
                                            label: Text(sizes.contains(acres)
                                                ? t('Other', 'മറ്റൊന്ന്')
                                                : _areaLabel(acres)),
                                            onPressed: _customArea)
                                      ])
                                    ]
                                  ]
                                ]
                              ],
                              if ((!widget.growing && d != null) ||
                                  crop == 'paddy') ...[
                                const SizedBox(height: 5),
                                _water(),
                              ],
                              const SizedBox(height: 10),
                              if (!widget.growing &&
                                  d != null &&
                                  water != null) ...[
                                if (checking) const LinearProgressIndicator(),
                                Row(children: [
                                  Expanded(
                                      child: Text(temp == null
                                          ? (checking
                                              ? t('Checking weather…',
                                                  'കാലാവസ്ഥ പരിശോധിക്കുന്നു…')
                                              : t('Weather unavailable',
                                                  'കാലാവസ്ഥ ലഭ്യമല്ല'))
                                          : boundary != null
                                              ? '${t("Plot weather", "കൃഷിയിടത്തിലെ കാലാവസ്ഥ")} • ${temp.round()}°C'
                                              : '${town(d)} • ${temp.round()}°C · ${t("town reading", "നഗരത്തിലെ താപനില")}')),
                                  IconButton(
                                      onPressed:
                                          checking ? null : () => _choose(d),
                                      icon: const Icon(Icons.refresh),
                                      tooltip: t('Refresh weather',
                                          'കാലാവസ്ഥ പുതുക്കൂ'))
                                ]),
                                if (!checking && temp == null)
                                  _history(plan, d)
                                else if (temp != null)
                                  DecoratedBox(
                                      decoration: BoxDecoration(
                                          color: Colors.white,
                                          borderRadius:
                                              BorderRadius.circular(20),
                                          border: Border.all(
                                              color: const Color(0xffdce6dd))),
                                      child: Padding(
                                          padding: const EdgeInsets.fromLTRB(
                                              14, 16, 14, 0),
                                          child: CropOptions(
                                              key: _options,
                                              status: plan,
                                              ml: ml,
                                              compact: true,
                                              onListen: say,
                                              onDiscuss: () => talk(),
                                              onMarket: market))),
                                if (_rain() case final String forecast)
                                  TextButton.icon(
                                      onPressed: () => say(forecast),
                                      icon: const Icon(Icons.umbrella_outlined),
                                      label: Text(forecast)),
                                if (boundary != null)
                                  OutlinedButton.icon(
                                      icon: const Icon(
                                          Icons.agriculture_outlined),
                                      label: Text(t('Already planted?',
                                          'വിള നട്ടിട്ടുണ്ടോ?')),
                                      onPressed: () async {
                                        final fresh = await GuestPlot.load();
                                        if (context.mounted && fresh != null) {
                                          Navigator.push(
                                              context,
                                              MaterialPageRoute(
                                                  builder: (_) => QuickPlot(
                                                      growing: true,
                                                      savedPlot: fresh)));
                                        }
                                      })
                              ],
                              if (crop != null) ...[
                                Text(sellingStep(crop, ml),
                                    style: const TextStyle(
                                        fontSize: 18,
                                        fontWeight: FontWeight.w600)),
                                if (extras.isNotEmpty)
                                  ExtraIncomeCard(
                                      key: PageStorageKey('guest-$crop'),
                                      ideas: extras,
                                      ml: ml,
                                      listen: say,
                                      check: talk),
                                FilledButton.icon(
                                    onPressed: () => talk(),
                                    icon: const Icon(Icons.mic),
                                    label: Text(t('Listen and talk',
                                        'കേൾക്കാം, സംസാരിക്കാം'))),
                                OutlinedButton.icon(
                                    onPressed: () => market(crop),
                                    icon: const Icon(Icons.storefront),
                                    label: Text(
                                        t('Check market prices', 'വിപണി വില')))
                              ],
                              if (!widget.growing && !locating && d == null)
                                TextButton.icon(
                                    onPressed: () => market(''),
                                    icon: const Icon(Icons.public),
                                    label: Text(t('Markets across India',
                                        'ഇന്ത്യയിലെ വിപണികൾ')))
                            ]))))));
  }
}

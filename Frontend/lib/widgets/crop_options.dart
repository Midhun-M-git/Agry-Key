import '../utils/crop_mix.dart';
import '../utils/federated_model.dart';
import '../utils/harvest_check.dart';
import 'package:flutter/services.dart';
import '../utils/farm_income.dart';
import '../utils/plot_outlook.dart';
import '../utils/district_returns.dart';
import 'district_returns_card.dart';
import 'crop_picture.dart';
import '../utils/seasonal_fit.dart';
import '../utils/crop_guide.dart';
import '../services/tts_service.dart';
import '../screens/ai_assistant_screen.dart';
import '../utils/crop_brief.dart';
import 'crop_reason.dart';
import 'package:flutter/material.dart';
import '../services/planting_cycle.dart';
import '../utils/decision_evidence_utils.dart';

String? historicalCostNote(Map status, String id, String name, bool ml) {
  final data = status['state_cost_history'];
  if (status['plot_state'] != 'Kerala' ||
      data is! Map ||
      data['region'] != 'Kerala' ||
      data['source'] != 'https://www.ecostat.kerala.gov.in/dataset/66' ||
      data['data_quality'] != 'HISTORICAL' ||
      data['unit'] != 'INR/ha' ||
      data['year'] != '2022-23' ||
      data['cost_a'] is! Map) {
    return null;
  }
  final rows = data['cost_a'][id];
  if (rows is! Map ||
      rows.isEmpty ||
      rows.values.any((v) => v is! int || v <= 0)) {
    return null;
  }
  final amounts = rows.values
      .map((v) => (v * 0.40468564224 / 100).round() * 100)
      .toList()
    ..sort();
  final low = amounts.first;
  final high = amounts.last;
  final amount =
      low == high ? '$low' : (ml ? '$low മുതൽ $high വരെ' : '$low to $high');
  return ml
      ? '$name. ഇത് പഴയ കണക്കാണ്. 2022 മുതൽ 2023 വരെയുള്ള കേരളത്തിലെ സർക്കാർ കണക്കിൽ ഒരേക്കറിന് ഏകദേശം $amount രൂപ ചെലവായി. എല്ലാ ചെലവും ഇതിൽ ഉൾപ്പെടില്ല. ഇന്നത്തെ ചെലവ് വേറെയാകാം.'
      : '$name. This is an old Kerala government figure. In 2022 to 2023 the recorded cost was about $amount rupees per acre. It leaves out some expenses. Costs today may differ.';
}

class CropOptions extends StatefulWidget {
  final bool compact;
  final SaleRound? saleRound;
  final ValueChanged<String>? onListen;
  final VoidCallback? onDiscuss;
  final Map status;
  final String? current;
  final bool ml;
  final ValueChanged<String>? onAsk;
  final ValueChanged<String>? onMarket;
  const CropOptions(
      {super.key,
      required this.status,
      this.saleRound,
      this.current,
      this.ml = false,
      this.compact = false,
      this.onListen,
      this.onDiscuss,
      this.onMarket,
      this.onAsk});

  @override
  State<CropOptions> createState() => CropOptionsState();
}

class CropOptionsState extends State<CropOptions> {
  final _items = <CropGuideItem>[];
  final _cropIds = <String>[];
  String? _selectedId;
  String? _firstChoice;
  String summaryForHome = '';
  String? suggestedCrop;
  String? suggestedReason;
  String? alternative;
  String? profitAdvice;
  String? costAdvice;
  final _surveys = <String, SurveyMargin>{};
  SurveyMargin? surveyFor(String id) => _surveys[id];
  SurveyMargin? _offerBasis;
  ({double kg, double cost})? _projected;
  bool get canCheckOffer =>
      suggestedCrop != null &&
      (_offerBasis?.saleKg != null || _projected != null);
  String? checkOffer(double price) {
    if (!canCheckOffer) return null;
    final sale = _projected;
    final reply = sale == null
        ? _offerBasis?.offer(price, ml)
        : projectedOffer(sale, price, ml);
    return reply == null ? null : '$suggestedCrop. $reply';
  }

  String _financialAdvice = '';
  String get firstChoice => _firstChoice ?? _financialAdvice;
  String get seasonalSummary {
    if (firstChoice.isNotEmpty) return firstChoice;
    if (status['cache_expired'] == true) return '';
    final names = _items
        .where((item) => item.brief == null)
        .take(3)
        .map((item) => item.name)
        .join(', ');
    if (names.isEmpty) return '';
    return ml
        ? 'ഈ സീസണിൽ പരിഗണിക്കാവുന്ന വിളകൾ $names. ഇവയ്ക്ക് ലാഭം ഉറപ്പിക്കാനാവില്ല.'
        : 'For this season, you could consider $names. I can’t confirm profit for these crops.';
  }

  CropGuide? conversationGuide() {
    if (_items.isEmpty || !mounted) return null;
    final index = _cropIds.indexWhere((id) => id == _selectedId);
    return CropGuide(_items, ml, index < 0 ? 0 : index);
  }

  Widget? voiceGuide(String question) {
    final guide = conversationGuide();
    if (guide == null) return null;
    return AIAssistantScreen(guide: guide, initialQuestion: question);
  }

  Map get status => widget.status;
  bool get ml => widget.ml;
  String? get current => widget.current;
  ValueChanged<String>? get onAsk => widget.onAsk;
  @override
  Widget build(BuildContext context) {
    _firstChoice = null;
    _surveys.clear();
    _offerBasis = null;
    _projected = null;
    alternative =
        profitAdvice = costAdvice = suggestedCrop = suggestedReason = null;
    summaryForHome = '';
    _items.clear();
    _cropIds.clear();

    final raw = status['telemetry'];
    final telemetry = raw is Map ? raw : const {};
    final cards = <Widget>[];
    final seen = <String>{};
    final rows = <String, Map>{};
    final verified = status['byCrop'];
    bool lacksWater(String id) =>
        status['irrigation'] == false &&
        seasonalProfiles[canonicalCrop(id)]?.irrigation == true;
    final gaps = status['missing_evidence'];
    final excluded = telemetry['excluded'];
    String exclusion(Object? reason) => switch (reason) {
          'location' => ml ? 'സ്ഥലം വ്യക്തമല്ല' : 'Confirm location',
          'region' => ml ? 'പ്രാദേശിക വിവരമില്ല' : 'No regional calendar',
          'sowing_window' => ml ? 'നടീൽ സമയമല്ല' : 'Outside planting window',
          'soil_ph' =>
            ml ? 'മണ്ണിന്റെ pH പരിധിക്ക് പുറത്ത്' : 'Soil pH outside range',
          'temperature' =>
            ml ? 'താപനില പരിധിക്ക് പുറത്ത്' : 'Temperature outside range',
          _ => ml ? 'പ്രാദേശിക പരിശോധന വേണം' : 'Needs a local check',
        };
    final blocked = status['geo_resolution_status'] == 'AMBIGUOUS' ||
        status['recommendation_status'] == 'LOCATION_REQUIRED' ||
        (gaps is List &&
            gaps.any(const {'location', 'plot_selection', 'area'}.contains));
    if (!blocked && status['cache_expired'] != true && verified is Map) {
      for (final row in verified.values.whereType<Map>()) {
        final name = '${row['crop_name'] ?? ''}'.trim();
        if (name.isEmpty ||
            !isVerifiedFinancialScenario(row) ||
            sameCrop(current, '${row['crop_id']}', name)) {
          continue;
        }

        final id = row['crop_id'];
        if (id is! String ||
            canonicalCrop(id).isEmpty ||
            !seen.add(canonicalCrop(id))) {
          continue;
        }
        if (lacksWater(id) || (excluded is Map && excluded.containsKey(id))) {
          continue;
        }
        rows[id] = row;
        cards.add(_option(ml ? malayalamCropNames[id] ?? name : name, id, row, [
          if (row['main_risks'] is List)
            ...(row['main_risks'] as List).whereType<String>().take(2),
        ]));
      }
    }

    final count = cards.length;
    final risk = switch (status['comparison_risk_preference']) {
      'CONSERVATIVE' => ml ? 'അപകടസാധ്യത കുറയ്ക്കുക' : 'Prioritize lower risk',
      'AGGRESSIVE' =>
        ml ? 'വരുമാനത്തിന് മുൻഗണന' : 'Prioritize potential return',
      'BALANCED' =>
        ml ? 'വരുമാനവും അപകടസാധ്യതയും പരിഗണിക്കുക' : 'Balance return and risk',
      _ => null,
    };
    final ideas = status['seasonal_crop_ideas'];
    final legacy = telemetry['seasonal_candidates'];
    final details = telemetry['seasonal_details'];
    final soil = telemetry['screening_soil'] ?? telemetry['soilgrids'];
    final weather = telemetry['open_meteo'];
    final candidates =
        ideas is List && (status['explicit_ideas'] == true || ideas.isNotEmpty)
            ? ideas.whereType<Map>()
            : [
                if (legacy is List)
                  for (final id in legacy.whereType<String>()) {'crop_id': id}
              ];
    final today = DateTime.now()
        .toUtc()
        .add(const Duration(hours: 5, minutes: 30))
        .toIso8601String()
        .split('T')
        .first;
    final fits = <String, SeasonalFit>{};
    final local = status['calendar_only'] == true &&
        widget.compact &&
        current?.trim().isNotEmpty != true &&
        count == 0;
    bool temperatureRisk = false;
    if (!blocked) {
      for (final idea in candidates) {
        final id = idea['crop_id'];
        if (id is! String || canonicalCrop(id).isEmpty) continue;
        if (lacksWater(id)) continue;
        if (excluded is Map && excluded.containsKey(id)) continue;
        final info = details is Map && details[id] is Map
            ? details[id] as Map
            : const {};
        final name =
            (info['crop_name'] ?? idea['crop_name'] ?? id.replaceAll('_', ' '))
                .toString();
        if (sameCrop(current, id, name) || !seen.add(canonicalCrop(id))) {
          continue;
        }
        final window = '${info['window'] ?? telemetry['season'] ?? ''}'
            .replaceAll('_', ' ');
        final region = info['region'] ?? '';
        final ph = status['lab_ph'] ?? (soil is Map ? soil['ph_level'] : null);
        final temp = (weather is Map ? weather['temperature_c'] : null) ??
            status['recent_temperature'];
        final range = info['ph_range'];
        final profile = seasonalProfiles[id];
        final temperatures = info['temperature_range_c'] ??
            (profile == null ? null : [profile.temp.$1, profile.temp.$2]);
        final label = ml ? (malayalamCropNames[id] ?? name) : name;

        final fit = local
            ? SeasonalFit.calendarMatch(status, id, info, today)
            : SeasonalFit.check(status, id, info, today);
        final outlook = telemetry['crop_outlook'];
        final forecast = outlook is Map ? outlook[id] : null;
        if (forecast is Map &&
            forecast['as_of'] == today &&
            forecast['district'] == status['plot_district'] &&
            forecast['forecast_days'] is int &&
            forecast['forecast_days'] > 0 &&
            forecast['temperature_days_in_range'] is int &&
            forecast['temperature_days_in_range'] < forecast['forecast_days']) {
          temperatureRisk = true;
        }
        if (local && status['irrigation'] is bool && fit == null) continue;
        // An irrigation-dependent calendar match can remain in details,
        // but cannot lead the field plan until water is confirmed.
        final needsWater =
            profile?.irrigation == true && status['irrigation'] != true;
        if (fit != null && !needsWater) fits[id] = fit;
        cards.add(_option(label, id, const {}, [
          if (needsWater)
            ml
                ? 'ജലസേചനം ഉറപ്പുണ്ടെങ്കിൽ മാത്രം ഈ വിള പരിഗണിക്കൂ.'
                : 'Consider this crop only with confirmed irrigation.',
          if (window.trim().isEmpty)
            ml
                ? 'നടീൽ സമയം പ്രാദേശിക കൃഷി ഓഫീസിൽ സ്ഥിരീകരിക്കുക.'
                : 'Confirm the planting dates with your local agricultural officer.'
          else if (ml)
            switch (window) {
              'PUNCHA' => 'ഇത് പുഞ്ചക്കൃഷിക്ക് അനുയോജ്യമായ നടീൽ മാസമാണ്.',
              'ALL SEASON' =>
                'നടീൽ കലണ്ടർ പ്രകാരം ഈ മാസം നടാം. ജലലഭ്യത ഉറപ്പാക്കുക.',
              _ => 'നടീൽ കലണ്ടർ പ്രകാരം ഈ മാസം $label നടാം.',
            }
          else
            'The ${'$region $window'.trim()} planting window matches this month.',
          if (ph is num && range is List && range.length == 2)
            '${ml ? 'മണ്ണിന്റെ ഏകദേശ pH' : 'Estimated soil pH'} $ph · ${ml ? 'വിളയുടെ പരിധി' : 'crop range'} ${range.join('–')}'
          else
            ml
                ? 'മണ്ണിന്റെ pH പരിശോധിക്കുക.'
                : 'Check soil pH before planting.',
          if (temp is num && temperatures is List && temperatures.length == 2)
            '${ml ? 'താപനില' : 'Current temperature'} $temp°C · ${ml ? 'വിളയുടെ പരിധി' : 'crop range'} ${temperatures.join('–')}°C'
          else
            ml ? 'താപനില പരിശോധിക്കുക.' : 'Confirm the local temperature.',
          if (ml && id == 'paddy' && window == 'PUNCHA')
            'ഡിസംബർ–ജനുവരിയിൽ നടുമ്പോൾ ജലസേചനം ഉറപ്പാക്കണം.'
          else if (info['notes'] != null)
            '${info['notes']}',
          if (info['source'] != null)
            ml && '${info['source']}'.startsWith('KAU ')
                ? 'കേരള കാർഷിക സർവകലാശാല · ${info['as_of'] ?? ''}'
                : '${info['source']} · ${info['as_of'] ?? ''}',
        ]));
      }
    }
    final common = commonCrops(status, today);
    final ordered = fits.values.toList()..sort((a, b) => a.compare(b));
    final margins = _surveys;
    if (count == 0) {
      for (final fit in ordered) {
        final ref = SurveyMargin.forFit(status, fit);
        if (ref != null) {
          margins[fit.id] = ref;
          final index = _cropIds.indexOf(fit.id);
          final item = _items[index];
          _items[index] = CropGuideItem(item.name, null, ref.comparison(ml),
              ref.buyerTarget(ml) ?? ref.basis(ml));
        }
      }
      orderSurveyOptions(ordered, margins);
    }
    final reference = ordered.isEmpty ? null : margins[ordered.first.id];
    final oldLoss = reference != null && reference.net <= 0;
    // The KVK trial predates the district survey and has a different cost
    // basis. Display only as historical context, never for forecast/ranking.
    // https://kvkpalakkad.kau.in/achievements
    final trialAcres = count == 0 && ordered.firstOrNull?.id == 'groundnut'
        ? palakkadArea(status)
        : null;
    final trialNet = trialAcres != null && trialAcres <= 25000
        ? (20538 * trialAcres * 0.40468564224).round()
        : null;
    final trial = trialNet == null
        ? null
        : ml
            ? 'പഴയ പാലക്കാട് കെവികെ പരീക്ഷണം • ഈ വിസ്തീർണത്തിന് ₹$trialNet മിച്ചം. ഇന്നത്തെ കണക്കല്ല.'
            : 'Old Palakkad KVK trial • ₹$trialNet surplus at this area. No current estimate.';
    final labels = {
      for (var i = 0; i < _items.length; i++) _cropIds[i]: _items[i].name
    };
    final date = saleDay(DateTime.now());
    int? signal(String id) {
      final crop = canonicalCrop(id);
      final days =
          rows[id]?['crop_duration_days'] ?? seasonalProfiles[crop]?.days;
      if (days is! int || days <= 0 || days > 730) return null;
      return widget.saleRound?.models[crop]?.signal(date, afterDays: days);
    }

    final ranking = rankHarvests(
        rows, status['comparison_risk_preference'], labels, ml,
        common: common,
        signals: {
          for (final id in rows.keys)
            if (signal(id) case final int s) id: s
        });
    final eligible = count > 0
        ? ranking.ids
        : [
            for (final fit in ordered)
              if (fit == ordered.first ||
                  margins[fit.id] == null ||
                  margins[fit.id]!.net > 0)
                fit.id
          ];
    final warning = eligible.isNotEmpty && signal(eligible.first) == -1
        ? (ml
            ? 'വിളവെടുപ്പ് സമയത്തെ ജില്ലാ പഠനഫലം ദുർബലമാണ്. നടും മുമ്പ് രണ്ടുപേരോട് വില ചോദിക്കൂ.'
            : 'The district sale model shows a weak signal for harvest time. Check two buyer offers before planting.')
        : null;
    final onlyLosses = count == 0 && ordered.length > 1 && eligible.length == 1;
    final comparison = onlyLosses
        ? (ml
            ? 'മറ്റു വിളകളുടെ കണക്കിൽ മുഴുവൻ ചെലവും തിരികെ കിട്ടില്ല. നടും മുമ്പ് വാങ്ങുന്നവരോട് വില ചോദിക്കൂ.'
            : 'The other crops do not cover full costs in these comparisons. Check buyer offers before adding a side crop.')
        : eligible.isEmpty
            ? (count == 0
                ? ''
                : ml
                    ? 'കണക്കാക്കിയ വിളകളിൽ ചെലവ് കഴിഞ്ഞ് മിച്ചമില്ല. നടുന്നതിന് മുമ്പ് വിലയും ചെലവും ഉറപ്പാക്കുക.'
                    : 'None of the estimated crops shows a positive net. Confirm buyer prices and costs before planting.')
            : [ranking.why, planText(eligible, labels, rows, common, ml)]
                .whereType<String>()
                .join(' ');
    final acres = blocked ? null : palakkadArea(status);
    _financialAdvice = count > 0 ? comparison : '';
    Widget marketLink(String name) => OutlinedButton.icon(
        icon: const Icon(Icons.storefront),
        onPressed: () => widget.onMarket!(name),
        label: Text(
            ml ? 'വിപണി വില നോക്കാം • $name' : 'Check market prices • $name'));
    if (count > 0 && eligible.isNotEmpty) {
      // The expanded cards, voice guide and compact choice must agree.
      for (final id in eligible.reversed) {
        final index = _cropIds.indexOf(id);
        _items.insert(0, _items.removeAt(index));
        _cropIds.insert(0, _cropIds.removeAt(index));
        cards.insert(0, cards.removeAt(index));
      }
    }
    Widget returnsCard(String? focus) => DistrictReturnsCard(
        acres: acres!,
        ml: ml,
        current: current,
        focus: focus,
        excluded: excluded is Map ? excluded : const {},
        month: DateTime.parse(today).month);
    if (count == 0 && fits.isNotEmpty) {
      final best = ordered.first;
      final index = _cropIds.indexOf(best.id);
      final item = _items[index];
      final fieldReason = best.reason(ml, status['lab_ph'] != null);
      final reason = [
        if (reference != null) reference.basis(ml),
        if (trial != null) trial,
        fieldReason
      ].join(' ');
      final title = local && !oldLoss
          ? (ml
              ? 'ഈ മാസത്തെ സാധ്യത • ${item.name}'
              : 'Seasonal option • ${item.name}')
          : oldLoss
              ? (ml
                  ? '${item.name} • വില ഉറപ്പാക്കിയ ശേഷം മാത്രം'
                  : '${item.name} • confirm a buyer before planting')
              : current?.trim().isNotEmpty == true
                  ? (ml
                      ? 'അടുത്ത വിളയായി ${item.name} പരിഗണിക്കാം'
                      : 'Consider ${item.name} for the next crop')
                  : (ml
                      ? '${item.name} ആദ്യം പരിഗണിക്കാം'
                      : 'Consider ${item.name} first');
      final caution = reference?.comparison(ml) ??
          (trial != null
              ? ''
              : ml
                  ? 'വിലയും ചെലവും ഒത്തുനോക്കണം.'
                  : 'Compare buyer prices with costs.');
      final saved = status['snapshot_utc'] == null
          ? ''
          : (ml
              ? 'സൂക്ഷിച്ച കൃഷിയിട വിവരങ്ങൾ അനുസരിച്ച്. '
              : 'Using saved field information. ');
      final nextStep = ml
          ? 'നടുന്നതിന് മുമ്പ് വാങ്ങുന്നവരോട് ഏത് ഇനത്തിനാണ് ആവശ്യക്കാരുള്ളതെന്ന് ചോദിക്കൂ.'
          : 'Before planting, ask local buyers which variety they want.';
      _firstChoice =
          "$saved$title. $caution $reason $comparison $nextStep".trim();
      _items.removeAt(index);
      _items.insert(
          0,
          reference != null
              ? item
              : CropGuideItem(
                  item.name, null, fieldReason, trial ?? item.history));
      _cropIds.insert(0, _cropIds.removeAt(index));
      final details = cards.removeAt(index);
      cards.insert(
          0,
          Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (!widget.compact) ...[
              Text(title,
                  key: const Key('first-crop-choice'),
                  style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                      color: const Color(0xff165b31),
                      fontWeight: FontWeight.bold)),
              const SizedBox(height: 6),
              Text(caution,
                  style: const TextStyle(fontWeight: FontWeight.bold)),
              FilledButton.icon(
                  onPressed: () => TTSService.speak(_firstChoice ?? '',
                      language: ml ? 'ml' : 'en'),
                  icon: const Icon(Icons.volume_up),
                  label: Text(ml ? 'കാരണം കേൾക്കാം' : 'Hear why')),
              if (widget.onMarket != null) marketLink(item.name),
            ],
            if (widget.compact && reference != null)
              Text(reference.headline(ml),
                  style: const TextStyle(fontWeight: FontWeight.bold)),
            Text(reason),
            if (margins.isNotEmpty) ...[
              Text(ml
                  ? 'കേരള സാമ്പത്തിക സ്ഥിതിവിവര വകുപ്പ് • 2023–24 • A2, A4'
                  : 'Kerala DES • 2023–24 • tables A2, A4'),
              for (final other in ordered.skip(1))
                if (margins[other.id] != null)
                  Text(
                      '${_items[_cropIds.indexOf(other.id)].name} • ${margins[other.id]!.headline(ml)}',
                      key: ValueKey('survey-${other.id}')),
            ],
            if (comparison.isNotEmpty)
              Padding(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  child: Text(comparison)),
            Text(ml ? 'ഇനി ചെയ്യേണ്ടത്' : 'Before you plant',
                style: Theme.of(context).textTheme.titleMedium),
            Text(nextStep),
            if (acres != null) returnsCard(best.id),
            details,
            if (cards.isNotEmpty)
              Text(
                  ml
                      ? 'നടീൽ കാലം ചേരുന്ന മറ്റു വിളകൾ'
                      : 'Other crops in season',
                  style: Theme.of(context).textTheme.titleMedium),
          ]));
    }
    Widget heading(String title) => Semantics(
        header: true,
        child: Padding(
            padding: const EdgeInsets.only(top: 16, bottom: 6),
            child:
                Text(title, style: Theme.of(context).textTheme.titleMedium)));
    final expandedAdvice =
        Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (status['checked_on'] != null)
        Text(
            '${ml ? 'സൂക്ഷിച്ച വിവരം · പരിശോധിച്ചത്' : 'Saved advice · checked on'} ${status['checked_on']} · ${status['cache_expired'] == true ? (ml ? 'പഴയത്. പുതുക്കുക.' : 'Stale. Refresh before use.') : (ml ? '24 മണിക്കൂറിനുള്ളിൽ' : 'Within 24 hours')}'),
      if (count > 0 && comparison.isNotEmpty) ...[
        if (!widget.compact)
          FilledButton.icon(
              label: Text(ml ? 'കണക്ക് കേൾക്കാം' : 'Hear the comparison'),
              icon: const Icon(Icons.volume_up),
              onPressed: () =>
                  TTSService.speak(comparison, language: ml ? 'ml' : 'en')),
        Text(comparison),
        if (!widget.compact && widget.onMarket != null && eligible.isNotEmpty)
          marketLink(_items.first.name),
      ],
      if (_firstChoice != null) ...cards,
      if (_firstChoice == null && count == 0 && acres != null)
        returnsCard(null),
      if (cards.isNotEmpty)
        FilledButton.icon(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 56)),
            icon: const Icon(Icons.record_voice_over),
            label:
                Text(ml ? 'വിളകളെക്കുറിച്ച് കേൾക്കാം' : 'Hear my crop options'),
            onPressed: () {
              final screen = voiceGuide('');
              if (screen != null) {
                Navigator.push(
                    context, MaterialPageRoute(builder: (_) => screen));
              }
            }),
      if (count == 0 && _firstChoice == null && !blocked && cards.isNotEmpty)
        ...cards,
      if (_firstChoice == null) ...[
        heading(ml
            ? 'ചെലവും പ്രതീക്ഷിക്കുന്ന ലാഭവും'
            : 'Costs and estimated profit'),
        if (blocked)
          Text(ml
              ? 'ഒരു കൃഷിയിടം തിരഞ്ഞെടുത്ത് സ്ഥലവും വിസ്തീർണവും ഉറപ്പാക്കുക.'
              : 'Confirm one plot, its location and area to see alternatives.')
        else if (count == 0)
          Text(ml
              ? 'ലാഭം താരതമ്യം ചെയ്യാൻ ഇപ്പോൾ കഴിയില്ല. വിളവ്, വിൽപ്പനവില, ആകെ ചെലവ് എന്നിവ പരിശോധിക്കുക.'
              : 'We can’t compare profits yet. Check the expected harvest, selling price and total costs.')
        else if (count == 1)
          Text(ml
              ? 'ഒരു വിളയ്ക്ക് മാത്രമേ ലാഭം കണക്കാക്കാൻ കഴിഞ്ഞുള്ളൂ.'
              : 'We could estimate profit for only one crop.'),
        if (count > 0 && risk != null)
          Text(
              '${ml ? 'വിളകൾ തിരഞ്ഞെടുത്തതിലെ മുൻഗണന' : 'How crops are ordered'} · $risk'),
        ...cards.take(count),
        heading(ml
            ? 'ഈ സീസണിൽ പരിഗണിക്കാവുന്ന വിളകൾ'
            : 'Crops to consider this season'),
        if (cards.length == count)
          Text(ml
              ? 'മറ്റ് വിളകൾക്ക് വിവരങ്ങൾ പോരാ. സ്ഥലവും സീസണും പരിശോധിക്കുക.'
              : 'No other crop is confirmed for this planting season. Check your location and season.')
        else
          Text(ml
              ? 'നടീൽ കലണ്ടർ മാത്രം നോക്കിയുള്ള നിർദേശങ്ങളാണിവ. ലാഭം ഉറപ്പിച്ചിട്ടില്ല. മണ്ണും വെള്ളവും അനുയോജ്യമാണോ എന്ന് കൃഷി ഓഫീസറോട് ചോദിക്കുക.'
              : 'These crops match the planting calendar only. We can’t confirm profit. Ask your local agricultural officer to check soil and water needs.'),
        if (count > 0) ...cards.skip(count),
      ],
      if (excluded is Map && excluded.isNotEmpty)
        ExpansionTile(
            key: const PageStorageKey<String>("excluded-crop-reasons"),
            title: Text(ml
                ? 'മറ്റു വിളകൾ ഒഴിവാക്കിയ കാരണം'
                : 'Why other crops were excluded'),
            children: [
              for (final entry in excluded.entries)
                if (!sameCrop(current, '${entry.key}', '${entry.key}'))
                  Text(
                      "${ml ? malayalamCropNames[entry.key] ?? entry.key : entry.key} · ${exclusion(entry.value)}")
            ])
    ]);
    if (!widget.compact) return expandedAdvice;
    final picked = eligible.isNotEmpty;
    final name = picked ? _items.first.name : '';
    final title = local && picked && !oldLoss
        ? (ml ? 'ഈ മാസത്തെ സാധ്യത • $name' : 'Seasonal option • $name')
        : oldLoss
            ? (ml
                ? '$name • ആദ്യം വില ഉറപ്പാക്കൂ'
                : '$name • confirm a buyer first')
            : picked
                ? (current?.trim().isNotEmpty == true
                    ? (ml ? 'അടുത്ത വിള • $name' : 'Next crop • $name')
                    : (ml ? 'പരിഗണിക്കാം • $name' : 'Consider $name'))
                : (ml ? 'വിള തീരുമാനിച്ചിട്ടില്ല' : 'No crop confirmed');
    final stale = status['cache_expired'] == true;
    final net = picked && count > 0
        ? (rows[eligible.first]!['expected_net_profit_inr'] as num).round()
        : null;
    String nextCheck() {
      if (status['recommendation_status'] == 'BUDGET_CONSTRAINED') {
        return ml
            ? 'ഈ വിളകൾക്ക് ചെലവ് കൂടുതലാണ്. കുറഞ്ഞ ചെലവുള്ള വിള നോക്കാം.'
            : 'These crops exceed your budget. Check lower-cost options.';
      }
      if (temperatureRisk) {
        return ml
            ? 'വരുന്ന ദിവസങ്ങളിൽ താപനില ചേരില്ല. നടീൽ മാറ്റിവച്ച് കാലാവസ്ഥ വീണ്ടും നോക്കൂ.'
            : 'Forecast temperatures are outside the crop range. Wait and check the forecast again.';
      }
      if (local && status['irrigation'] == null) {
        return ml
            ? 'താഴെ നനയ്ക്കാൻ കഴിയുമോ എന്ന് പറയൂ.'
            : 'Tell me below if you can irrigate.';
      }
      if (local && weather == null && status['recent_temperature'] == null) {
        return ml
            ? 'പുതിയ കാലാവസ്ഥ ലഭിക്കാൻ മുകളിലെ പുതുക്കൽ അമർത്തൂ.'
            : 'Tap refresh above to check local temperatures.';
      }
      if (status['irrigation'] is bool) {
        final water = status['irrigation'] == true
            ? (ml ? 'നനയ്ക്കാം.' : 'Irrigation confirmed.')
            : (ml ? 'മഴയെ ആശ്രയിച്ചുള്ള കൃഷി.' : 'Rain-fed plot.');
        return ml
            ? '$water വിള ഉറപ്പാക്കാൻ മണ്ണിന്റെ വിവരം താഴെ പരിശോധിക്കൂ.'
            : '$water Check the soil details below before choosing a crop.';
      }
      return ml
          ? 'മണ്ണും വെള്ളവും പരിശോധിക്കൂ.'
          : 'Check soil and water first.';
    }

    final hint = reference?.comparison(ml) ??
        trial ??
        (stale
            ? (ml ? 'പഴയ വിവരം. പുതുക്കൂ.' : 'Advice expired. Refresh first.')
            : blocked
                ? (ml
                    ? 'സ്ഥലവും വിസ്തീർണവും ഉറപ്പാക്കൂ.'
                    : 'Confirm your plot and area.')
                : count > 0 && !picked
                    ? (ml
                        ? 'ലാഭം കാണുന്നില്ല. വില വീണ്ടും നോക്കൂ.'
                        : 'No positive return. Check buyer prices.')
                    : !picked
                        ? nextCheck()
                        : net != null
                            ? harvestSummary(rows[eligible.first]!, ml) ??
                                (ml
                                    ? 'കണക്ക് പരിശോധിക്കൂ.'
                                    : 'Check the amounts first.')
                            : (ml
                                ? 'ഏകദേശം ${ordered.first.days} ദിവസം • ലാഭം ഉറപ്പില്ല'
                                : 'About ${ordered.first.days} days • profit uncertain'));
    final leadRow = net == null ? null : rows[eligible.first];
    final floor = leadRow == null ? null : breakEvenPrice(leadRow);
    final downside = leadRow == null
        ? null
        : downsideSummary(leadRow, ml, useModel: ranking.modeled);
    final busy =
        picked && common?.contains(canonicalCrop(eligible.first)) == true;
    final other = picked
        ? eligible
            .skip(1)
            .where((id) => !busy || !common!.contains(canonicalCrop(id)))
            .firstOrNull
        : null;
    final second = other == null ? null : _items[_cropIds.indexOf(other)].name;
    final repeated = busy &&
        status['planting']['repeated'] is List &&
        (status['planting']['repeated'] as List)
            .contains(canonicalCrop(eligible.first));
    final caution = !busy
        ? null
        : [
            repeated
                ? (ml
                    ? 'രണ്ട് മാസമായി വിവരം നൽകിയവരിൽ ഈ വിളയുടെ പങ്ക് കൂടുതലാണ്.'
                    : 'High share on reporting farms two months running.')
                : (ml
                    ? 'വിവരം നൽകിയവരിൽ ഈ വിളയുടെ പങ്ക് കൂടുതലാണ്.'
                    : 'High share on reporting farms.'),
            second == null
                ? (ml
                    ? 'വാങ്ങുന്നയാളെ ആദ്യം ഉറപ്പാക്കൂ.'
                    : 'Confirm demand first.')
                : (ml ? 'പകരം $second കൂടി നോക്കൂ.' : 'Also check $second.')
          ].join(' ');
    final target = reference?.buyerTarget(ml);
    final check = target != null || oldLoss
        ? target ??
            (ml
                ? 'ഇന്നത്തെ വിലയും ചെലവും ഉറപ്പാക്കാതെ നടരുത്.'
                : 'Check today’s costs and a buyer’s offer before planting.')
        : reference?.scenario != null
            ? (ml
                ? 'പഴയ വിളവും ചെലവും അടിസ്ഥാനമാക്കി. വണ്ടിക്കൂലി കുറയ്ക്കണം.'
                : 'Past yield and costs. Deduct delivery. No price forecast.')
            : reference != null
                ? (ml
                    ? 'ഈ വിസ്തീർണത്തിലെ പഴയ കണക്ക്. ഇപ്പോഴത്തെ പ്രവചനമല്ല.'
                    : 'Past figures for this area. No current forecast.')
                : floor != null
                    ? (ml
                        ? 'പ്രതീക്ഷിച്ച വിളവിൽ ചെലവ് കിട്ടാൻ ₹$floor/കിലോ'
                        : 'Break even at ₹$floor/kg with expected yield')
                    : picked && count == 0 && status['irrigation'] != true
                        ? (ml
                            ? 'നടും മുമ്പ് മണ്ണിലെ ഈർപ്പവും നീർവാർച്ചയും പരിശോധിക്കൂ.'
                            : 'Check soil moisture and drainage before planting.')
                        : picked && status['lab_ph'] == null
                            ? (ml
                                ? 'നടും മുമ്പ് മണ്ണ് പരിശോധിക്കൂ.'
                                : 'Test soil before planting.')
                            : '';
    final priceItems = [
      for (final f in ordered)
        if (margins[f.id]?.scenario != null)
          (name: labels[f.id]!, ref: margins[f.id]!)
    ];
    final skipped = onlyLosses
        ? [
            for (final fit in ordered.skip(1))
              if (margins[fit.id] case final SurveyMargin margin)
                '${labels[fit.id]}. ${margin.comparison(ml)}'
          ]
        : <String>[];
    final nextAction = onlyLosses && reference == null && trial == null
        ? (ml
            ? 'മറ്റു വിളകൾക്ക് പഴയ കണക്കിൽ ചെലവ് തിരികെ കിട്ടിയില്ല. നടും മുമ്പ് രണ്ട് വാങ്ങുന്നവരോട് വില ചോദിക്കൂ.'
            : 'The other crops fell short of full costs in this comparison. Ask two buyers for offers before planting.')
        : check;
    final outlook = picked
        ? priceOutlook(status, eligible.first, DateTime.now(), ml)
        : null;
    final spoken = [
      title,
      hint,
      if (downside != null) downside,
      if (nextAction.isNotEmpty) nextAction,
      if (caution != null) caution,
      if (outlook != null) outlook
    ].map((sentence) => sentence.replaceFirst(RegExp(r'[.]+$'), '')).join('. ');
    summaryForHome = '${spoken.trim()}.';
    suggestedCrop = picked ? name : null;
    if (local && picked) _firstChoice = summaryForHome;
    _offerBasis = reference;
    if (reference != null) {
      costAdvice = '$name. ${reference.costSummary(ml)}';
    } else if (leadRow != null &&
        leadRow['total_cultivation_cost_inr'] is num) {
      final amount = (leadRow['total_cultivation_cost_inr'] as num).round();
      costAdvice = ml
          ? '$name. ഏകദേശ കൃഷിച്ചെലവ് ₹$amount.'
          : '$name. Estimated cultivation cost ₹$amount.';
    }
    _projected = projectedSale(leadRow);
    if (picked) {
      if (other != null && second != null) {
        final otherRow = rows[other];
        final figures = otherRow == null ? null : harvestSummary(otherRow, ml);
        final detail = figures ?? margins[other]?.headline(ml);
        alternative = [
          ml ? 'പകരം $second പരിഗണിക്കാം.' : 'Another option is $second.',
          if (detail != null) detail,
          ml
              ? 'നടും മുമ്പ് വെള്ളവും വിപണിയും ഉറപ്പാക്കൂ.'
              : 'Confirm water and buyer demand first.'
        ].join(' ');
      } else if (onlyLosses) {
        alternative = comparison;
      }
      profitAdvice = reference != null
          ? canCheckOffer && target != null
              ? '$name. $hint $target'
              : '$name. $hint. ${reference.basis(ml)}'
          : trial != null
              ? '$name. $trial'
              : net == null
                  ? (ml
                      ? '$name. ലാഭം കണക്കാക്കാൻ വിവരം പോരാ. ഏത് ഇനമാണ് വേണ്ടതെന്ന് രണ്ട് വാങ്ങുന്നവരോട് ചോദിക്കൂ.'
                      : '$name. I can’t verify profit yet. Ask two buyers which variety they want before planting.')
                  : [name, hint, downside, check]
                      .whereType<String>()
                      .join('. ');
    }
    suggestedReason = !picked
        ? null
        : count == 0
            ? [
                if (warning != null) warning,
                ordered.first.reason(ml, status['lab_ph'] != null),
                if (reference != null) reference.comparison(ml),
                if (reference != null) reference.basis(ml)
              ].join(' ')
            : [
                warning,
                ranking.why,
                _items.first.brief?.why ?? _items.first.check
              ].whereType<String>().join(' ');
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        if (picked &&
            const {
              'paddy',
              'banana',
              'tapioca',
              'ginger',
              'groundnut',
              'coconut'
            }.contains(canonicalCrop(eligible.first))) ...[
          Container(
              padding: const EdgeInsets.all(5),
              decoration: const BoxDecoration(
                  shape: BoxShape.circle, color: Color(0xfffff2d3)),
              child: CustomPaint(
                  size: const Size.square(42),
                  painter: CropPicture(canonicalCrop(eligible.first)))),
          const SizedBox(width: 10)
        ],
        Expanded(
            child: Text(title,
                key: const Key('compact-choice'),
                style: Theme.of(context).textTheme.titleLarge?.copyWith(
                    height: 1.18,
                    fontWeight: FontWeight.w800,
                    color: const Color(0xff104631)))),
        if (widget.onDiscuss != null)
          IconButton.filledTonal(
              key: const Key('play-crop-summary'),
              tooltip: ml ? 'കേൾക്കാം' : 'Listen',
              style: IconButton.styleFrom(
                  backgroundColor: const Color(0xffffdb69),
                  foregroundColor: const Color(0xff143e30),
                  minimumSize: const Size.square(48)),
              icon: const Icon(Icons.volume_up_rounded),
              onPressed: () => widget.onListen != null
                  ? widget.onListen!(spoken)
                  : TTSService.speak(spoken, language: ml ? 'ml' : 'en'))
      ]),
      const SizedBox(height: 12),
      if (warning != null)
        Text(warning, key: const Key('district-sale-warning')),
      if (leadRow != null && net != null)
        _HarvestAmounts(row: leadRow, ml: ml, spoken: hint)
      else
        Text(hint,
            style: TextStyle(
                fontSize: 16,
                height: 1.4,
                fontWeight: FontWeight.w600,
                color: oldLoss
                    ? const Color(0xff943b11)
                    : const Color(0xff1a362d))),
      if (downside != null)
        Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Text(downside,
                style: const TextStyle(
                    fontWeight: FontWeight.w600, color: Color(0xff884219)))),
      if (nextAction.isNotEmpty)
        Container(
            margin: const EdgeInsets.only(top: 10, bottom: 4),
            padding: const EdgeInsets.all(11),
            decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(12),
                color: oldLoss
                    ? const Color(0xfffff0d3)
                    : const Color(0xffecf5ea)),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Icon(
                  oldLoss
                      ? Icons.warning_amber_rounded
                      : Icons.fact_check_outlined,
                  size: 21,
                  color: const Color(0xff315645)),
              const SizedBox(width: 9),
              Expanded(
                  child: Text(nextAction,
                      style: const TextStyle(
                          fontSize: 15, color: Color(0xff183c2f))))
            ])),
      if (caution != null)
        Padding(padding: const EdgeInsets.only(top: 6), child: Text(caution)),
      if (outlook != null) Text(outlook),
      const SizedBox(height: 8),
      if (widget.onDiscuss != null)
        FilledButton.icon(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 48)),
            onPressed: widget.onDiscuss,
            icon: const Icon(Icons.mic),
            label: Text(ml ? 'കേൾക്കാം, സംസാരിക്കാം' : 'Listen and talk'))
      else
        FilledButton.icon(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 48)),
            onPressed: () => widget.onListen != null
                ? widget.onListen!(spoken)
                : TTSService.speak(spoken, language: ml ? 'ml' : 'en'),
            icon: const Icon(Icons.volume_up),
            label: Text(ml ? 'കേൾക്കാം' : 'Listen')),
      if (picked && widget.onMarket != null) ...[
        const SizedBox(height: 6),
        marketLink(name)
      ],
      if (widget.onDiscuss != null && priceItems.isNotEmpty)
        OutlinedButton.icon(
            key: const Key('price-change'),
            icon: const Icon(Icons.trending_down_rounded),
            label: Text(priceItems.length == 1
                ? (ml
                    ? '${priceItems.first.name} • വില കുറഞ്ഞാൽ?'
                    : 'What if ${priceItems.first.name} prices fall?')
                : (ml ? 'വില കുറഞ്ഞാൽ?' : 'What if prices fall?')),
            onPressed: () => showModalBottomSheet<void>(
                context: context,
                isScrollControlled: true,
                useSafeArea: true,
                builder: (_) => _PriceChange(ml: ml, items: priceItems))),
      if (skipped.isNotEmpty && widget.onDiscuss != null)
        ExpansionTile(
            tilePadding: EdgeInsets.zero,
            key: ValueKey('shortfalls-$name'),
            title:
                Text(ml ? 'മറ്റു വിളകളുടെ കണക്ക്' : 'Other crops after costs'),
            children: [
              for (final line in skipped)
                ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(line),
                    trailing: IconButton(
                        icon: const Icon(Icons.volume_up),
                        tooltip: ml ? 'കേൾക്കാം' : 'Listen',
                        onPressed: () => widget.onListen != null
                            ? widget.onListen!(line)
                            : TTSService.speak(line,
                                language: ml ? 'ml' : 'en')))
            ]),
      if (second != null && alternative != null && widget.onDiscuss != null)
        ExpansionTile(
            key: ValueKey('compare-${status["plot_id"]}-$name-$second'),
            tilePadding: EdgeInsets.zero,
            leading: const Icon(Icons.compare_arrows_rounded),
            title: Text(ml ? 'പകരം $second?' : 'Compare $second'),
            children: [
              Row(children: [
                Expanded(child: Text(alternative!)),
                IconButton(
                    tooltip: ml ? 'കേൾക്കാം' : 'Listen',
                    onPressed: () => widget.onListen != null
                        ? widget.onListen!(alternative!)
                        : TTSService.speak(alternative!,
                            language: ml ? 'ml' : 'en'),
                    icon: const Icon(Icons.volume_up))
              ])
            ]),
      ExpansionTile(
          key: PageStorageKey('why-${status["plot_id"]}-$name'),
          tilePadding: EdgeInsets.zero,
          title: Text(ml ? 'കാരണവും മറ്റു വിളകളും' : 'Why and other crops'),
          children: [expandedAdvice])
    ]);
  }

  Widget _option(String name, String id, Map row, List<String> reasons) {
    final forecast = harvestForecast(status, row);
    final history = row.isEmpty &&
            !(palakkadArea(status) != null &&
                palakkadReturns.any((r) => r.id == id))
        ? historicalCostNote(status, id, name, ml)
        : null;
    final brief = row.isEmpty
        ? null
        : CropBrief(
            name: name,
            ml: ml,
            leading: false,
            alternatives: const {},
            scenario: null,
            investment: row['investment_requirement_inr'] is num
                ? row['investment_requirement_inr']
                : null,
            durationDays: row['crop_duration_days'] is int
                ? row['crop_duration_days']
                : null,
            downside: row['conservative_return_inr'] is num
                ? row['conservative_return_inr']
                : null,
            cost: row['total_cultivation_cost_inr'],
            earnings: row['expected_net_profit_inr']);
    _cropIds.add(id);
    _items.add(CropGuideItem(name, brief, reasons.firstOrNull ?? '',
        brief == null ? spokenHistory(id, palakkadArea(status), ml) : null));
    return Card(
        key: ValueKey(id),
        color: const Color(0xfff2f8f3),
        child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (brief != null)
                    _Earnings(brief)
                  else
                    Text(name, style: Theme.of(context).textTheme.titleLarge),
                  if (history != null)
                    TextButton.icon(
                      onPressed: () =>
                          TTSService.speak(history, language: ml ? 'ml' : 'en'),
                      icon: const Icon(Icons.volume_up),
                      label:
                          Text(ml ? 'പഴയ ചെലവ് കേൾക്കാം' : 'Hear past costs'),
                    ),
                  ExpansionTile(
                      key: PageStorageKey('details-$id'),
                      tilePadding: EdgeInsets.zero,
                      onExpansionChanged: (open) {
                        if (open) {
                          _selectedId = id;
                        }
                      },
                      title: Text(ml ? 'വിശദാംശങ്ങൾ' : 'Details'),
                      children: [
                        for (final reason in reasons) Text(reason),
                        if (history != null) Text(history),
                        if (brief != null)
                          CropReason(
                              name: name,
                              id: id,
                              status: status,
                              item: row,
                              ml: ml),
                        if (forecast != null)
                          TextButton.icon(
                            icon: const Icon(Icons.copy_rounded),
                            onPressed: () async {
                              await Clipboard.setData(ClipboardData(
                                  text: exportForecast(forecast)));
                              if (!mounted) return;
                              ScaffoldMessenger.of(context).showSnackBar(SnackBar(
                                  content: Text(ml
                                      ? 'വിള, വിസ്തീർണം, കണക്ക് എന്നിവ പകർത്തി. വിളവെടുപ്പിന് ശേഷം താരതമ്യം ചെയ്യാം.'
                                      : 'Copied crop, area and estimate. Save before harvest to check against receipts.')));
                            },
                            label: Text(ml
                                ? 'വിളവെടുപ്പിന് ശേഷം പരിശോധിക്കാൻ കണക്ക് പകർത്താം'
                                : 'Copy estimate for a harvest check'),
                          ),
                        if (onAsk != null)
                          TextButton(
                              onPressed: () => onAsk!(name),
                              child: Text(
                                  ml ? 'കൂടുതൽ ചോദിക്കുക' : 'Ask about $name'))
                      ])
                ])));
  }
}

class _Earnings extends StatefulWidget {
  final CropBrief brief;
  const _Earnings(this.brief);
  @override
  State<_Earnings> createState() => _EarningsState();
}

class _EarningsState extends State<_Earnings> {
  bool showWhy = false;
  @override
  Widget build(BuildContext context) {
    final b = widget.brief, t = b.t;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(b.name,
          style: const TextStyle(fontSize: 23, fontWeight: FontWeight.bold)),
      const SizedBox(height: 8),
      Text(b.label),
      Text(b.money(b.earnings.abs()),
          style: TextStyle(
              fontSize: 32,
              fontWeight: FontWeight.w800,
              color: b.earnings < 0
                  ? const Color(0xff9c3526)
                  : const Color(0xff14512f))),
      Wrap(spacing: 16, children: [
        Text('${t("Sales", "വിൽപ്പന")} ${b.money(b.earnings + b.cost)}'),
        Text('${t("Cost", "ചെലവ്")} ${b.money(b.cost)}')
      ]),
      Text(b.caution, style: const TextStyle(fontSize: 13)),
      const SizedBox(height: 10),
      FilledButton.icon(
          style: FilledButton.styleFrom(
              backgroundColor: const Color(0xff185335),
              minimumSize: const Size(0, 48)),
          onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => AIAssistantScreen(brief: b))),
          icon: const Icon(Icons.graphic_eq),
          label: Text(t('Talk about ${b.name}', 'സംസാരിക്കാം'))),
      Wrap(spacing: 8, children: [
        ChoiceChip(
            label: Text(t('Why?', 'എന്തുകൊണ്ട്?')),
            selected: showWhy,
            onSelected: (v) => setState(() => showWhy = v)),
      ]),
      if (showWhy) Text(b.why),
    ]);
  }
}

class _HarvestAmounts extends StatelessWidget {
  final Map row;
  final bool ml;
  final String spoken;
  const _HarvestAmounts(
      {required this.row, required this.ml, required this.spoken});
  @override
  Widget build(BuildContext context) {
    final days = row['crop_duration_days'];
    final net = row['expected_net_profit_inr'] as num;
    final cost = row['total_cultivation_cost_inr'] as num;
    final sales = net + cost;
    if (!sales.isFinite) return Text(spoken);
    Widget line(IconData icon, String label, int amount,
        {bool strong = false}) {
      final style = TextStyle(
          fontSize: strong ? 18 : 15,
          fontWeight: strong ? FontWeight.bold : FontWeight.w500,
          color: const Color(0xff154e34));
      return Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(children: [
            Icon(icon, color: const Color(0xff236544), size: 20),
            const SizedBox(width: 8),
            Expanded(child: Text(label, style: style)),
            const SizedBox(width: 4),
            Expanded(
                child: Text('₹$amount', textAlign: TextAlign.end, style: style))
          ]));
    }

    return Semantics(
        label: spoken,
        excludeSemantics: true,
        child: Container(
            margin: const EdgeInsets.symmetric(vertical: 10),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
                color: const Color(0xffedf7ef),
                borderRadius: BorderRadius.circular(14)),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                      [
                        ml
                            ? 'ഒരു വിളവെടുപ്പിന്റെ ഏകദേശ കണക്ക്'
                            : 'Estimate for one harvest',
                        if (days is int && days > 0)
                          ml ? '$days ദിവസം' : '$days days'
                      ].join(' • '),
                      style: const TextStyle(
                          color: Color(0xff365440), fontSize: 13)),
                  const SizedBox(height: 5),
                  line(Icons.storefront, ml ? 'വിൽപ്പന' : 'Sales',
                      sales.round()),
                  line(Icons.receipt_long_outlined, ml ? 'ചെലവ്' : 'Costs',
                      cost.round()),
                  const Divider(),
                  line(Icons.account_balance_wallet_outlined,
                      ml ? 'മിച്ചം' : 'Left after costs', net.floor(),
                      strong: true)
                ])));
  }
}

/// A local sensitivity check. It never changes the quotes, rankings or model.
class _PriceChange extends StatefulWidget {
  final bool ml;
  final List<({String name, SurveyMargin ref})> items;
  const _PriceChange({required this.ml, required this.items});
  @override
  State<_PriceChange> createState() => _PriceChangeState();
}

class _PriceChangeState extends State<_PriceChange> {
  int drop = 20;
  bool get ml => widget.ml;
  String t(String en, String mal) => ml ? mal : en;
  String line(({String name, SurveyMargin ref}) item) {
    final ref = item.ref;
    final quote = ref.scenario!;
    final price = quote.price * (100 - drop) / 100;
    final sales = drop == 0 ? ref.output : (quote.kg * price).round();
    String amount(int net) {
      final digits = net.abs().toString();
      final grouped = StringBuffer('₹');
      for (var i = 0; i < digits.length; i++) {
        final left = digits.length - i;
        if (i > 0 && left >= 3 && left.isOdd) grouped.write(',');
        grouped.write(digits[i]);
      }
      return net < 0
          ? t('$grouped loss', '$grouped നഷ്ടം')
          : net == 0
              ? t('Break even', 'ചെലവ് തിരികെ കിട്ടും')
              : t('$grouped left', '$grouped മിച്ചം');
    }

    final rate = price.toStringAsFixed(2);
    final cash = amount(sales - ref.paidCost);
    final full = amount(sales - ref.cost);
    return t(
        '${item.name} at ₹$rate/kg\nAfter paid costs · $cash\nAfter full costs · $full',
        '${item.name} ₹$rate/കിലോ കിട്ടിയാൽ\nപണച്ചെലവ് കഴിഞ്ഞ് · $cash\nമുഴുവൻ ചെലവ് കഴിഞ്ഞ് · $full');
  }

  String get note => t(
      'Example using past yields and 2023–24 costs. Full costs include family labour, land and capital. Delivery is extra. Prices may differ at harvest.',
      'പഴയ വിളവും 2023–24 ലെ ചെലവും വച്ചുള്ള ഉദാഹരണം. കുടുംബാധ്വാനം, ഭൂമി, മൂലധനം എന്നിവയും മുഴുവൻ ചെലവിൽ ഉൾപ്പെടും. വണ്ടിക്കൂലി വേറെ. വിളവെടുപ്പിൽ വില മാറാം.');
  String get heading => drop == 0
      ? t('At reported prices', 'റിപ്പോർട്ട് ചെയ്ത വിലയിൽ')
      : t('If prices fall $drop%', 'വില $drop% കുറഞ്ഞാൽ');
  String basis(SurveyMargin ref) {
    final q = ref.scenario!;
    return '${q.day} · ₹${q.price.toStringAsFixed(2)}/${t("kg", "കിലോ")}';
  }

  void listen() => TTSService.speak(
      [
        heading,
        for (final item in widget.items) '${line(item)}. ${basis(item.ref)}',
        note
      ].join('. '),
      language: ml ? 'ml' : 'en');
  @override
  void dispose() {
    TTSService.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => SafeArea(
      child: SingleChildScrollView(
          padding: const EdgeInsets.all(20),
          child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              mainAxisSize: MainAxisSize.min,
              children: [
                Row(children: [
                  Expanded(
                      child: Text(heading,
                          style: Theme.of(context).textTheme.titleLarge)),
                  IconButton(
                      onPressed: listen,
                      icon: const Icon(Icons.volume_up),
                      tooltip: t('Listen', 'കേൾക്കാം')),
                  const CloseButton()
                ]),
                Wrap(spacing: 8, children: [
                  for (final percent in [0, 10, 20, 30])
                    ChoiceChip(
                        label: Text(
                            percent == 0 ? t('Same', 'അതേ വില') : '−$percent%'),
                        selected: drop == percent,
                        onSelected: (_) {
                          setState(() => drop = percent);
                          listen();
                        })
                ]),
                for (final item in widget.items)
                  ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text(line(item),
                          style: const TextStyle(fontWeight: FontWeight.w700)),
                      subtitle: Text(basis(item.ref))),
                Text(note)
              ])));
}

import '../utils/crop_mix.dart';
import '../utils/plot_outlook.dart';
import '../utils/district_returns.dart';
import 'district_returns_card.dart';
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
        cards.add(_option(ml ? _names[id] ?? name : name, id, row, [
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
        final label = ml ? (_names[id] ?? name) : name;

        final fit = SeasonalFit.check(status, id, info, today);
        if (fit != null) fits[id] = fit;
        cards.add(_option(label, id, const {}, [
          if (profile?.irrigation == true && status['irrigation'] == false)
            ml
                ? 'ജലസേചനം ലഭ്യമല്ലെങ്കിൽ ഈ വിള ഒഴിവാക്കൂ.'
                : 'Avoid this crop without irrigation.',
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
    final eligible = count > 0
        ? rows.keys
            .where((id) => rows[id]!['expected_net_profit_inr'] > 0)
            .toList()
        : ordered.map((f) => f.id).toList();
    if (count > 0) {
      eligible.sort((a, b) => (rows[b]!['expected_net_profit_inr'] as num)
          .compareTo(rows[a]!['expected_net_profit_inr']));
    }
    final comparison = eligible.isEmpty
        ? (count == 0
            ? ''
            : ml
                ? 'കണക്കാക്കിയ വിളകളിൽ ചെലവ് കഴിഞ്ഞ് മിച്ചമില്ല. നടുന്നതിന് മുമ്പ് വിലയും ചെലവും ഉറപ്പാക്കുക.'
                : 'None of the estimated crops shows a positive net. Confirm buyer prices and costs before planting.')
        : planText(
            eligible,
            {
              for (var i = 0; i < _items.length; i++)
                _cropIds[i]: _items[i].name
            },
            rows,
            common,
            ml);
    final acres = blocked ? null : palakkadArea(status);
    _financialAdvice = count > 0 ? comparison : '';
    Widget marketLink(String name) => OutlinedButton.icon(
        icon: const Icon(Icons.storefront),
        onPressed: () => widget.onMarket!(name),
        label: Text(
            ml ? 'വിപണി വില നോക്കാം • $name' : 'Check market prices • $name'));
    if (count > 0 && eligible.isNotEmpty) {
      final lead = _cropIds.indexOf(eligible.first);
      _items.insert(0, _items.removeAt(lead));
      _cropIds.insert(0, _cropIds.removeAt(lead));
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
      final reason = best.reason(ml, status['lab_ph'] != null);
      final title = current?.trim().isNotEmpty == true
          ? (ml
              ? 'അടുത്ത വിളയായി ${item.name} പരിഗണിക്കാം'
              : 'Consider ${item.name} for the next crop')
          : (ml
              ? '${item.name} ആദ്യം പരിഗണിക്കാം'
              : 'Consider ${item.name} first');
      final caution =
          ml ? 'ലാഭം ഉറപ്പിച്ചിട്ടില്ല.' : 'Profit is still uncertain.';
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
      _items.insert(0, CropGuideItem(item.name, null, reason, item.history));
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
            Text(reason),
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
                      "${ml ? _names[entry.key] ?? entry.key : entry.key} · ${exclusion(entry.value)}")
            ])
    ]);
    if (!widget.compact) return expandedAdvice;
    final picked = eligible.isNotEmpty;
    final name = picked ? _items.first.name : '';
    final title = picked
        ? (current?.trim().isNotEmpty == true
            ? (ml ? 'അടുത്ത വിള • $name' : 'Next crop • $name')
            : (ml ? 'പരിഗണിക്കാം • $name' : 'Consider $name'))
        : (ml ? 'വിള തീരുമാനിച്ചിട്ടില്ല' : 'No crop confirmed');
    final stale = status['cache_expired'] == true;
    final net = picked && count > 0
        ? (rows[eligible.first]!['expected_net_profit_inr'] as num).round()
        : null;
    final hint = stale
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
                    ? (ml
                        ? 'മണ്ണും വെള്ളവും പരിശോധിക്കൂ.'
                        : 'Check soil and water first.')
                    : net != null
                        ? (ml
                            ? 'ഏകദേശ മിച്ചം ₹$net • ഉറപ്പില്ല'
                            : 'Estimated net ₹$net • not guaranteed')
                        : (ml
                            ? 'ഏകദേശം ${ordered.first.days} ദിവസം • ലാഭം ഉറപ്പില്ല'
                            : 'About ${ordered.first.days} days • profit uncertain');
    final check =
        picked && common?.contains(canonicalCrop(eligible.first)) == true
            ? (ml
                ? 'പലരും നടുന്നു. വാങ്ങുന്നവരോട് ചോദിക്കൂ.'
                : 'Widely planted. Check buyer demand.')
            : picked && status['lab_ph'] == null
                ? (ml
                    ? 'നടും മുമ്പ് മണ്ണ് പരിശോധിക്കൂ.'
                    : 'Test soil before planting.')
                : '';
    final outlook = picked
        ? priceOutlook(status, eligible.first, DateTime.now(), ml)
        : null;
    final spoken = [
      title,
      hint,
      if (check.isNotEmpty) check,
      if (outlook != null) outlook
    ].join('. ');
    summaryForHome = spoken.trim();
    suggestedCrop = picked ? name : null;
    suggestedReason =
        !picked ? null : (_items.first.brief?.why ?? _items.first.check);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(title,
          key: const Key('compact-choice'),
          style: Theme.of(context).textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.bold, color: const Color(0xff165b31))),
      Text(hint),
      if (outlook != null) Text(outlook),
      if (check.isNotEmpty) Text(check),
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
      if (picked && widget.onMarket != null) marketLink(name),
      ExpansionTile(
          key: PageStorageKey('why-${status["plot_id"]}-$name'),
          tilePadding: EdgeInsets.zero,
          title: Text(ml ? 'കാരണവും മറ്റു വിളകളും' : 'Why and other crops'),
          children: [expandedAdvice])
    ]);
  }

  Widget _option(String name, String id, Map row, List<String> reasons) {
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
                        if (onAsk != null)
                          TextButton(
                              onPressed: () => onAsk!(name),
                              child: Text(
                                  ml ? 'കൂടുതൽ ചോദിക്കുക' : 'Ask about $name'))
                      ])
                ])));
  }

  static const _names = {
    'paddy': 'നെല്ല്',
    'banana': 'വാഴ',
    'groundnut': 'നിലക്കടല',
    'coconut': 'തെങ്ങ്',
    'tapioca': 'കപ്പ',
    'ginger': 'ഇഞ്ചി',
    'vegetables': 'പച്ചക്കറികൾ'
  };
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

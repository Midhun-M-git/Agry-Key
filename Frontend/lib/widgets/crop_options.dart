import '../utils/crop_guide.dart';
import '../screens/ai_assistant_screen.dart';
import '../utils/crop_brief.dart';
import 'crop_reason.dart';
import 'package:flutter/material.dart';
import '../services/planting_cycle.dart';
import '../utils/decision_evidence_utils.dart';

class CropOptions extends StatefulWidget {
  final Map status;
  final String? current;
  final bool ml;
  final ValueChanged<String>? onAsk;
  const CropOptions(
      {super.key,
      required this.status,
      this.current,
      this.ml = false,
      this.onAsk});

  @override
  State<CropOptions> createState() => CropOptionsState();
}

class CropOptionsState extends State<CropOptions> {
  final _items = <CropGuideItem>[];
  final _cropIds = <String>[];
  String? _selectedId;
  String get seasonalSummary {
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

  Widget? voiceGuide(String question) {
    if (_items.isEmpty || !mounted) return null;
    final index = _cropIds.indexWhere((id) => id == _selectedId);
    final guide = CropGuide(_items, ml, index < 0 ? 0 : index);
    return AIAssistantScreen(guide: guide, initialQuestion: question);
  }

  Map get status => widget.status;
  bool get ml => widget.ml;
  String? get current => widget.current;
  ValueChanged<String>? get onAsk => widget.onAsk;
  @override
  Widget build(BuildContext context) {
    _items.clear();
    _cropIds.clear();

    final raw = status['telemetry'];
    final telemetry = raw is Map ? raw : const {};
    final cards = <Widget>[];
    final seen = <String>{};
    final verified = status['byCrop'];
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
    if (!blocked) {
      for (final idea in candidates) {
        final id = idea['crop_id'];
        if (id is! String || canonicalCrop(id).isEmpty) continue;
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
        final temperatures = info['temperature_range_c'];
        final label = ml ? (_names[id] ?? name) : name;

        cards.add(_option(label, id, const {}, [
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
    Widget heading(String title) => Semantics(
        header: true,
        child: Padding(
            padding: const EdgeInsets.only(top: 16, bottom: 6),
            child:
                Text(title, style: Theme.of(context).textTheme.titleMedium)));
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (status['checked_on'] != null)
        Text(
            '${ml ? 'സൂക്ഷിച്ച വിവരം · പരിശോധിച്ചത്' : 'Saved advice · checked on'} ${status['checked_on']} · ${status['cache_expired'] == true ? (ml ? 'പഴയത്. പുതുക്കുക.' : 'Stale. Refresh before use.') : (ml ? '24 മണിക്കൂറിനുള്ളിൽ' : 'Within 24 hours')}'),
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
      heading(
          ml ? 'ചെലവും പ്രതീക്ഷിക്കുന്ന ലാഭവും' : 'Costs and estimated profit'),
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
      ...cards.skip(count),
      if (excluded is Map && excluded.isNotEmpty)
        ExpansionTile(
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
  }

  Widget _option(String name, String id, Map row, List<String> reasons) {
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
    _items.add(CropGuideItem(name, brief, reasons.firstOrNull ?? ''));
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

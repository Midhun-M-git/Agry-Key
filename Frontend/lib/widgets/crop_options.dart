import 'dart:convert';
import '../utils/crop_guide.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../screens/ai_assistant_screen.dart';
import '../utils/crop_brief.dart';
import '../utils/crop_scenario.dart';
import '../core/api_config.dart';
import '../services/api_service.dart';
import '../utils/http_json.dart';
import '../utils/crop_planning.dart';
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
  int _selected = 0;
  Widget? voiceGuide(String question) {
    if (_items.isEmpty || !mounted) return null;
    final guide =
        CropGuide(_items, ml, _selected < _items.length ? _selected : 0);
    return AIAssistantScreen(guide: guide, initialQuestion: question);
  }

  Map get status => widget.status;
  bool get ml => widget.ml;
  String? get current => widget.current;
  ValueChanged<String>? get onAsk => widget.onAsk;
  Map<String, Quote> quotes = {};
  int revision = 0;
  bool loading = false;
  String? inFlight;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(CropOptions oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.status['plot_district'] != status['plot_district'] ||
        oldWidget.status['plot_state'] != status['plot_state'] ||
        oldWidget.status['district_yield_history'] !=
            status['district_yield_history']) {
      _load();
    }
  }

  Future<void> _load() async {
    final district = status['plot_district'];
    final history = status['district_yield_history'];
    if (status['plot_state'] != 'Kerala' ||
        district is! String ||
        district.trim().isEmpty ||
        history is! Map ||
        history.isEmpty) {
      revision++;
      inFlight = null;
      quotes = {};
      loading = false;
      return;
    }
    if (inFlight == district) return;
    final request = ++revision;
    inFlight = district;
    loading = true;
    quotes = {};
    final key = 'kerala_market_v1_$district';
    try {
      // Only public price observations. Revalidate date, units and district
      // on every use, including after a restart without network access.
      final cache = await SharedPreferences.getInstance();
      final saved = jsonDecode(cache.getString(key) ?? '[]');
      if (!mounted || revision != request) return;
      if (saved is List) {
        setState(() => quotes = localQuotes(saved, district, DateTime.now()));
      }
    } catch (_) {}
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/market/prices')
          .replace(queryParameters: {'state': 'Kerala', 'district': district});
      final response = await ApiService.requestWithAuth(
          method: 'GET', uri: uri, timeout: const Duration(seconds: 60));
      if (!mounted || revision != request || response.statusCode != 200) return;
      final rows = decodeJsonUtf8(response);
      if (rows is List) {
        final local = localQuotes(rows, district, DateTime.now());
        setState(() => quotes = local);
        final relevant = rows.whereType<Map>().where((row) =>
            local[row['crop']]?.day == row['observation_date'] &&
            local.containsKey(row['crop']) &&
            history.containsKey(row['crop']));
        final cache = await SharedPreferences.getInstance();
        if (mounted && revision == request) {
          await cache.setString(
              key,
              jsonEncode([
                for (final row in relevant)
                  {
                    for (final field in [
                      'unit',
                      'state',
                      'district',
                      'official_source',
                      'validation_status',
                      'crop',
                      'modal_price',
                      'mandi',
                      'observation_date'
                    ])
                      field: row[field]
                  }
              ]));
        }
      }
    } catch (_) {
      // The calendar and the input calculator remain usable without prices.
    } finally {
      if (mounted && revision == request) {
        inFlight = null;
        setState(() => loading = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    _items.clear();
    final telemetry = status['telemetry'];
    final verified = status['byCrop'];
    final cards = <Widget>[];
    final labels = <String>[];
    if (verified is Map) {
      for (final row in verified.values.whereType<Map>()) {
        final name = '${row['crop_name'] ?? ''}'.trim();
        if (name.isEmpty ||
            !isVerifiedFinancialScenario(row) ||
            sameCrop(current, '${row['crop_id']}', name)) {
          continue;
        }
        labels.add(name);
        cards.add(_option(name, '${row['crop_id']}', row,
            cards.isEmpty && row['expected_net_profit_inr'] > 0, [
          if (row['main_risks'] is List)
            ...(row['main_risks'] as List).whereType<String>().take(2),
        ]));
      }
    }
    final financial = cards.isNotEmpty;
    final scenarios =
        financial ? <CropScenario>[] : cropScenarios(status, quotes, current);
    final pick = scenarios.where((s) => s.ready).firstOrNull;
    final preview = pick ?? scenarios.where((s) => s.conditional).firstOrNull;
    if (!financial &&
        telemetry is Map &&
        telemetry['seasonal_candidates'] is List) {
      final gaps = status['missing_evidence'];
      if (gaps is List &&
          gaps.any(const {'location', 'plot_selection', 'area'}.contains)) {
        return Text(ml
            ? 'കൃഷിയിടവും വിസ്തീർണവും സ്ഥിരീകരിക്കുക.'
            : 'Confirm one plot, its location and area to see alternatives.');
      }
      final details = telemetry['seasonal_details'];
      final area = telemetry['area_acres'];
      final soil = telemetry['screening_soil'] ?? telemetry['soilgrids'];
      final weather = telemetry['open_meteo'];
      final ids =
          (telemetry['seasonal_candidates'] as List).whereType<String>();
      for (final id in {if (preview != null) preview.id, ...ids}) {
        if (id.trim().isEmpty) continue;
        final info = details is Map && details[id] is Map
            ? details[id] as Map
            : const {};
        final name = info['crop_name']?.toString() ?? id.replaceAll('_', ' ');
        if (sameCrop(current, id, name) ||
            (current != null && current == _names[id])) {
          continue;
        }
        final window = '${info['window'] ?? telemetry['season'] ?? ''}'
            .replaceAll('_', ' ');
        final region = info['region'] ?? '';
        final comparison = historicalComparison(
            id,
            status['plot_state'] ?? region,
            info['window'] ?? '',
            area is num ? area.toDouble() : 0);
        final ph = status['lab_ph'] ?? (soil is Map ? soil['ph_level'] : null);
        final temp = (weather is Map ? weather['temperature_c'] : null) ??
            status['recent_temperature'];
        final range = info['ph_range'];
        final temperatures = info['temperature_range_c'] ??
            const {
              'banana': [16, 38],
              'paddy': [18, 37],
              'tapioca': [20, 38],
              'groundnut': [20, 38],
              'ginger': [18, 35]
            }[id];
        final label = ml ? (_names[id] ?? name) : name;
        labels.add(label);
        cards.add(_option(
            label,
            id,
            const {},
            false,
            [
              ml
                  ? switch (window) {
                      'PUNCHA' =>
                        'ഇത് പുഞ്ചക്കൃഷിക്ക് അനുയോജ്യമായ നടീൽ മാസമാണ്.',
                      'ALL SEASON' =>
                        'നടീൽ കലണ്ടർ പ്രകാരം ഈ മാസം നടാം. ജലലഭ്യത ഉറപ്പാക്കുക.',
                      _ => 'നടീൽ കലണ്ടർ പ്രകാരം ഈ മാസം $label നടാം.',
                    }
                  : 'The ${'$region $window'.trim()} planting window matches this month.',
              if (ph is num && range is List && range.length == 2)
                '${ml ? 'മണ്ണിന്റെ ഏകദേശ pH' : 'Estimated soil pH'} $ph · ${ml ? 'വിളയുടെ പരിധി' : 'crop range'} ${range.join('–')}'
              else
                ml
                    ? 'മണ്ണിന്റെ pH പരിശോധിക്കുക.'
                    : 'Check soil pH before planting.',
              if (temp is num &&
                  temperatures is List &&
                  temperatures.length == 2)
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
            ],
            leading: pick?.id == id,
            alternatives: {
              for (final other in scenarios)
                if (other.id != id && other.ready)
                  (ml ? _names[other.id] ?? other.id : other.id): other.margin
            },
            comparison: comparison,
            scenario: scenarios.where((s) => s.id == id).firstOrNull));
      }
    }
    if (!financial && telemetry is! Map) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (loading && !financial && pick == null) ...[
        Text(ml
            ? 'പ്രാദേശിക വില പരിശോധിക്കുന്നു…'
            : 'Checking local market prices…'),
        const LinearProgressIndicator(),
      ] else if (preview == null && !financial)
        Text(ml ? 'മറ്റ് വിളകൾ' : 'Alternative crops',
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17)),
      const SizedBox(height: 6),
      if (cards.isEmpty)
        Text(ml
            ? 'ഇപ്പോൾ മറ്റൊരു വിള നിർദേശിക്കാൻ വിവരങ്ങൾ പോരാ.'
            : 'No other crop matches the available planting windows and field checks. Review your location and season.')
      else ...[
        if (!financial && preview == null && !loading)
          Text(ml
              ? 'വിള തിരഞ്ഞെടുക്കൂ.'
              : 'Profit is unverified. Choose a crop.'),
        FilledButton.icon(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 56)),
            icon: const Icon(Icons.record_voice_over, size: 30),
            label:
                Text(ml ? 'വിളകളെക്കുറിച്ച് കേൾക്കാം' : 'Hear my crop options'),
            onPressed: () {
              final screen = voiceGuide('');
              if (screen != null) {
                Navigator.push(
                    context, MaterialPageRoute(builder: (_) => screen));
              }
            }),
        if (cards.length == 1)
          cards.single
        else
          _CropPicker(
              key: ValueKey(status['plot_id']),
              labels: labels,
              cards: cards,
              onActive: (index) => _selected = index),
      ]
    ]);
  }

  Widget _option(
      String name, String id, Map row, bool best, List<String> reasons,
      {bool leading = false,
      Map<String, num> alternatives = const {},
      CropComparison? comparison,
      CropScenario? scenario}) {
    final brief = scenario == null && row.isEmpty
        ? null
        : CropBrief(
            name: name,
            ml: ml,
            leading: best || leading,
            alternatives: alternatives,
            scenario: scenario,
            cost: scenario?.cost ?? row['total_cultivation_cost_inr'],
            earnings: scenario?.margin ?? row['expected_net_profit_inr']);
    _items.add(CropGuideItem(name, brief, reasons.firstOrNull ?? ''));
    return Card(
        key: ValueKey(id),
        color: const Color(0xfff2f8f3),
        margin: const EdgeInsets.only(top: 10),
        child: Padding(
            padding: const EdgeInsets.all(14),
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (brief != null)
                _Earnings(brief)
              else
                Text(name,
                    style: const TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 16,
                        color: Color(0xff164830))),
              if (brief != null)
                ExpansionTile(
                    key: PageStorageKey('details-$id'),
                    tilePadding: EdgeInsets.zero,
                    title: Text(ml ? 'വിശദാംശങ്ങൾ' : 'Details'),
                    children: [
                      if (scenario != null) _ScenarioSummary(scenario, ml),
                      ..._details(id, name, row, best, reasons, scenario)
                    ])
              else ...[
                if (comparison != null) ...[
                  Text(ml
                      ? '2023–24 കേരള കണക്ക് · നിങ്ങളുടെ വിസ്തീർണത്തിന്'
                      : 'Kerala 2023–24 · scaled to your plot'),
                  Text(
                      ml
                          ? 'കൃഷിച്ചെലവ് കഴിഞ്ഞുള്ള മിച്ചം ₹${comparison.output - comparison.cost}'
                          : 'Margin over Cost A ₹${comparison.output - comparison.cost}',
                      style: const TextStyle(
                          fontSize: 17,
                          fontWeight: FontWeight.w700,
                          color: Color(0xff164830))),
                  Text(ml
                      ? 'വിളമൂല്യം ₹${comparison.output} − കൃഷിച്ചെലവ് ₹${comparison.cost}'
                      : 'Output value ₹${comparison.output} − cultivation costs ₹${comparison.cost}'),
                  Text(ml
                      ? 'പഴയ കണക്ക് മാത്രം. അധ്വാനവും പലിശയും അധികം.'
                      : 'Historical comparison only. Excludes family labour and interest on land and fixed capital.'),
                  Text('Kerala DES · 2023–24 · ${comparison.table}',
                      style: const TextStyle(fontSize: 12)),
                ],
                ExpansionTile(
                    key: PageStorageKey('seasonal-details-$id'),
                    tilePadding: EdgeInsets.zero,
                    title: Text(ml ? 'വിശദാംശങ്ങൾ' : 'Details'),
                    children: _details(id, name, row, best, reasons, scenario))
              ]
            ])));
  }

  List<Widget> _details(String id, String name, Map row, bool best,
          List<String> reasons, CropScenario? scenario) =>
      [
        for (final reason in reasons.where((s) => s.trim().isNotEmpty))
          Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(reason,
                  style:
                      const TextStyle(color: Color(0xff284438), height: 1.35))),
        CropReason(
            key: ValueKey((
              id,
              status['plot_state'],
              status['telemetry']?['area_acres'],
              status['plot_id']
            )),
            name: name,
            id: id,
            status: status,
            item: row,
            planningMargin: scenario?.margin,
            best: best,
            ml: ml),
        if (onAsk != null)
          TextButton(
              onPressed: () => onAsk!(name),
              child: Text(ml ? 'കൂടുതൽ ചോദിക്കുക' : 'Ask about $name')),
      ];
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

class _CropPicker extends StatefulWidget {
  const _CropPicker(
      {super.key,
      required this.labels,
      required this.cards,
      required this.onActive});
  final ValueChanged<int> onActive;
  final List<String> labels;
  final List<Widget> cards;
  @override
  State<_CropPicker> createState() => _CropPickerState();
}

class _CropPickerState extends State<_CropPicker> {
  Key? selected;
  @override
  Widget build(BuildContext context) {
    final active = widget.cards.any((card) => card.key == selected)
        ? selected
        : widget.cards.first.key;
    widget.onActive(widget.cards.indexWhere((c) => c.key == active));
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Wrap(spacing: 6, children: [
        for (final (index, card) in widget.cards.indexed)
          ChoiceChip(
            label: Text(widget.labels[index]),
            selected: active == card.key,
            onSelected: (_) {
              FocusScope.of(context).unfocus();
              setState(() => selected = card.key);
            },
          )
      ]),
      for (final card in widget.cards)
        Offstage(
            key: card.key,
            offstage: active != card.key,
            child: TickerMode(enabled: active == card.key, child: card))
    ]);
  }
}

class _ScenarioSummary extends StatelessWidget {
  final CropScenario s;
  final bool ml;
  const _ScenarioSummary(this.s, this.ml);
  @override
  Widget build(BuildContext context) {
    final price = s.quote.price.toStringAsFixed(2);
    final kg = s.saleKg.toStringAsFixed(0);
    final floor = s.minimumBid();
    final percent = (s.fraction * 100).round();
    final heading = s.margin >= 0
        ? (ml ? 'സാധ്യതയുള്ള മിച്ചം' : 'Potential surplus')
        : (ml ? 'സാധ്യതയുള്ള നഷ്ടം' : 'Potential loss');
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('$heading ₹${s.margin.abs()}',
          style: TextStyle(
              fontWeight: FontWeight.bold,
              fontSize: 20,
              color: s.margin >= 0
                  ? const Color(0xff164830)
                  : const Color(0xff953820))),
      Text(ml
          ? 'വിൽപ്പന ₹${s.sales} − കൃഷിച്ചെലവ് ₹${s.cost}'
          : 'Sales ₹${s.sales} − cultivation cost ₹${s.cost}'),
      Text(ml
          ? 'വിൽക്കാവുന്ന വിളവ് $kg കിലോ × ₹$price. ചെലവ് തിരിച്ചുപിടിക്കാൻ കിലോയ്ക്ക് ₹$floor വേണം.'
          : '$kg kg for sale at ₹$price/kg. Break-even price ₹$floor/kg.'),
      Text(ml
          ? 'വളം, ജൈവവളം എന്നിവയുടെ സൂചനാച്ചെലവ് ₹${s.fertilizer}. ഇത് വീണ്ടും കൂട്ടരുത്.'
          : 'Manure and fertilizer reference ₹${s.fertilizer}. Do not add this twice.'),
      if (s.irrigation == null)
        Text(ml
            ? 'ജലസേചനവും നീർവാർച്ചയും ഉറപ്പാക്കുക. മണ്ണ് പരിശോധിച്ച് വളത്തിന്റെ അളവ് തീരുമാനിക്കുക.'
            : 'Confirm irrigation, drainage and nutrient needs with a soil test before planting.'),
      if (!s.canCompare)
        Text(ml
            ? 'മണ്ണും കാലാവസ്ഥയും പരിശോധിച്ച ശേഷം മാത്രം തീരുമാനിക്കുക.'
            : 'Check soil and weather before deciding.'),
      Text(ml
          ? '2023–24 ലെ ചെലവും ${s.quote.day} ലെ വിലയും. കുടുംബാധ്വാനം, ഭൂമിയുടെയും മൂലധനത്തിന്റെയും പലിശ, അധിക വിപണന ചെലവ് എന്നിവ കുറച്ചിട്ടില്ല.'
          : '2023–24 costs and ${s.quote.day} prices. Harvest prices can change. Family labour, land and fixed capital interest and extra selling costs are excluded.'),
      if (s.plotHarvests > 0)
        Text(ml
            ? 'ഈ സ്ഥലത്തെ ${s.plotHarvests} വിളവെടുപ്പുകളുടെ ശരാശരി ${s.yieldRate} ടൺ/ഹെക്ടർ ആണ് കണക്കിൽ എടുത്തത്. ജില്ലാ ശരാശരി ${s.districtRate} ആണ്.'
            : 'Based on your ${s.plotHarvests} harvests here, I used ${s.yieldRate} t/ha. The district average was ${s.districtRate} t/ha.'),
      ExpansionTile(
          key: PageStorageKey('method-${s.id}'),
          tilePadding: EdgeInsets.zero,
          title: Text(ml ? 'എങ്ങനെ കണക്കാക്കി?' : 'How was this calculated?'),
          children: [
            Text(ml
                ? 'വിസ്തീർണം ${s.acres.toStringAsFixed(2)} ഏക്കർ. ${s.district} ജില്ലയിലെ ${s.year} ശരാശരി വിളവ് ${s.districtRate ?? s.yieldRate} ടൺ/ഹെക്ടർ. $percent% വിൽക്കാമെന്ന് കരുതി.'
                : '${s.acres.toStringAsFixed(2)} acres × ${s.yieldRate} t/ha after conversion to hectares. Assumes $percent% saleable. Kerala DES EARAS district reference for ${s.district}, ${s.year} was ${s.districtRate ?? s.yieldRate} t/ha.'),
            Text(ml
                ? 'AGMARKNET · ${s.district} · ${s.quote.day} · ${s.quote.markets} ചന്തകളിലെ മധ്യവില.'
                : 'AGMARKNET median of ${s.quote.markets} markets in ${s.district}, ${s.quote.day}.'),
            Text(ml
                ? 'കൃഷിച്ചെലവ് കേരള DES 2023–24 ജില്ലാ കണക്കാണ്. വളത്തിനുള്ള സംസ്ഥാന ശരാശരി ₹${s.fertilizer}. ഇത് വീണ്ടും കൂട്ടിയിട്ടില്ല.'
                : 'District Cost A from Kerala DES 2023–24. State manure and fertilizer reference ₹${s.fertilizer} for this area, already covered by the cost category.'),
            Text(ml
                ? 'വില 20% കുറഞ്ഞാൽ മിച്ചം ₹${s.downside}. ഇത് ഒരു സാധ്യത മാത്രമാണ്.'
                : 'If price falls 20%, the margin would be ₹${s.downside}. This is a stress test.'),
            if (s.soil.isNotEmpty)
              Text('${ml ? 'മണ്ണ്' : 'Soil'} · ${s.soil.replaceAll('_', ' ')}'),
          ]),
    ]);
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
    final s = b.scenario;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (b.leading && b.earnings > 0)
        Text(t('Top choice for this plot', 'ആദ്യം പരിഗണിക്കാം'),
            style: const TextStyle(
                color: Color(0xff356744), fontWeight: FontWeight.w600)),
      if (!b.leading && s != null && !s.ready)
        Text(t('Planning estimate only', 'ആസൂത്രണത്തിനുള്ള കണക്ക് മാത്രം'),
            style: const TextStyle(fontWeight: FontWeight.w600)),
      Text(b.name,
          style: const TextStyle(fontSize: 23, fontWeight: FontWeight.bold)),
      if (s != null)
        Text(t('${s.district} · ${s.acres.toStringAsFixed(2)} acres',
            '${s.district} · ${s.acres.toStringAsFixed(2)} ഏക്കർ')),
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
      if (s != null) ...[
        Text(t(
            'At ₹${s.quote.price.toStringAsFixed(2)}/kg. You need ₹${s.minimumBid()}/kg to cover cultivation.',
            'കിലോയ്ക്ക് ₹${s.quote.price.toStringAsFixed(2)} നിരക്കിൽ. കൃഷിച്ചെലവ് കിട്ടാൻ ₹${s.minimumBid()}/കിലോ വേണം.')),
        Text(
            t('2023–24 costs · Price ${s.quote.day}',
                '2023–24 ചെലവ് · വില ${s.quote.day}'),
            style: const TextStyle(fontSize: 12)),
        if (s.historicalPreview || !s.canCompare || s.irrigation == null)
          Text(b.why, style: const TextStyle(fontWeight: FontWeight.bold)),
      ],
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
        if (s != null)
          ActionChip(
              label: Text(
                  t('Check a buyer’s offer', 'വാങ്ങുന്ന വില പരിശോധിക്കാം')),
              onPressed: () => showModalBottomSheet<void>(
                  context: context,
                  isScrollControlled: true,
                  useSafeArea: true,
                  builder: (_) => BuyerOfferSheet(b))),
        if (s != null)
          ActionChip(
              label: Text(t('Price falls 20%', 'വില 20% കുറഞ്ഞാൽ')),
              onPressed: () => showModalBottomSheet<void>(
                  context: context,
                  builder: (_) => SafeArea(
                      child: Padding(
                          padding: const EdgeInsets.all(24),
                          child: Text(b.reply('price falls 20%')!,
                              style: const TextStyle(
                                  fontSize: 21,
                                  fontWeight: FontWeight.bold)))))),
      ]),
      if (showWhy) Text(b.why),
    ]);
  }
}

/// A private, temporary calculation. It never changes a quote or training data.
class BuyerOfferSheet extends StatefulWidget {
  const BuyerOfferSheet(this.brief, {super.key});
  final CropBrief brief;
  @override
  State<BuyerOfferSheet> createState() => _BuyerOfferSheetState();
}

class _BuyerOfferSheetState extends State<BuyerOfferSheet> {
  String bid = '', extra = '';
  double? amount(String text) {
    final raw = text.trim();
    if (!RegExp(r'^\d{1,9}(\.\d{0,2})?$').hasMatch(raw)) return null;
    return double.tryParse(raw);
  }

  @override
  Widget build(BuildContext context) {
    final b = widget.brief, t = b.t, s = b.scenario!;
    final price = bid.isEmpty ? s.quote.price : amount(bid);
    final expenses = extra.isEmpty ? 0.0 : amount(extra);
    final total = expenses == null ? null : s.cost + expenses;
    final balance =
        price == null || total == null ? null : s.saleKg * price - total;
    return SafeArea(
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(
            20, 20, 20, 20 + MediaQuery.viewInsetsOf(context).bottom),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(b.name, style: Theme.of(context).textTheme.titleLarge),
          Text(t(
              'Estimated sale quantity ${s.saleKg.round()} kg. Cultivation ${b.money(s.cost)}.',
              'വിൽക്കാവുന്ന വിളവ് ഏകദേശം ${s.saleKg.round()} കിലോ. കൃഷിച്ചെലവ് ${b.money(s.cost)}.')),
          const SizedBox(height: 16),
          TextField(
              keyboardType:
                  const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(
                  labelText:
                      t('Buyer’s price (₹/kg)', 'വാങ്ങുന്ന വില (₹/കിലോ)'),
                  helperText: t(
                      'Blank uses market price ₹${s.quote.price.toStringAsFixed(2)}/kg',
                      'വില നൽകിയില്ലെങ്കിൽ ചന്തവില ₹${s.quote.price.toStringAsFixed(2)}/കിലോ'),
                  helperMaxLines: 3),
              onChanged: (value) => setState(() => bid = value)),
          const SizedBox(height: 16),
          TextField(
              keyboardType:
                  const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(
                  labelText:
                      t('Extra costs for this plot (₹)', 'അധിക ചെലവുകൾ (₹)'),
                  helperText: t(
                      'Add freight, labour and interest only if excluded. Blank means ₹0.',
                      'ഉൾപ്പെടാത്ത യാത്രച്ചെലവും കൂലിയും പലിശയും മാത്രം ചേർക്കുക. നൽകിയില്ലെങ്കിൽ ₹0.'),
                  helperMaxLines: 4),
              onChanged: (value) => setState(() => extra = value)),
          const SizedBox(height: 16),
          if (balance == null || total == null)
            Text(t('Enter non-negative amounts with up to two decimal places.',
                'പൂജ്യമോ അതിൽ കൂടുതലോ നൽകുക. രണ്ട് ദശാംശം വരെ ഉപയോഗിക്കാം.'))
          else ...[
            Text(
                '${balance < 0 ? t("Possible loss", "സാധ്യതയുള്ള നഷ്ടം") : t("Amount left", "മിച്ചം")} ${b.money(balance.abs())}',
                style: TextStyle(
                    fontSize: 23,
                    fontWeight: FontWeight.bold,
                    color: balance < 0
                        ? Colors.red.shade900
                        : Colors.green.shade900)),
            Text(t(
                'To cover ${b.money(total)}, ask for at least ₹${s.minimumBid(total - s.cost)}/kg.',
                '${b.money(total)} ചെലവ് കിട്ടാൻ കിലോയ്ക്ക് കുറഞ്ഞത് ₹${s.minimumBid(total - s.cost)} ചോദിക്കുക.')),
          ],
          TextButton(
              onPressed: () => Navigator.pop(context),
              child: Text(t('Done', 'ശരി')))
        ]),
      ),
    );
  }
}

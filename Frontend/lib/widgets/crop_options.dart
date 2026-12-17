import 'crop_reason.dart';
import 'package:flutter/material.dart';
import '../services/planting_cycle.dart';
import '../utils/decision_evidence_utils.dart';

class CropOptions extends StatelessWidget {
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
  Widget build(BuildContext context) {
    final telemetry = status['telemetry'];
    final verified = status['byCrop'];
    final cards = <Widget>[];
    if (verified is Map) {
      for (final row in verified.values.whereType<Map>()) {
        final name = '${row['crop_name'] ?? ''}'.trim();
        if (name.isEmpty ||
            !isVerifiedFinancialScenario(row) ||
            sameCrop(current, '${row['crop_id']}', name)) {
          continue;
        }
        cards.add(_option(name, '${row['crop_id']}', row, cards.isEmpty, [
          if (row['main_risks'] is List)
            ...(row['main_risks'] as List).whereType<String>().take(2),
        ]));
      }
    }
    final financial = cards.isNotEmpty;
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
      final soil = telemetry['soilgrids'];
      final weather = telemetry['open_meteo'];
      for (final id
          in (telemetry['seasonal_candidates'] as List).whereType<String>()) {
        if (id.trim().isEmpty) continue;
        final info = details is Map && details[id] is Map
            ? details[id] as Map
            : const {};
        final name = info['crop_name']?.toString() ?? id.replaceAll('_', ' ');
        if (sameCrop(current, id, name)) {
          continue;
        }
        final window = '${info['window'] ?? telemetry['season'] ?? ''}'
            .replaceAll('_', ' ');
        final region = info['region'] ?? '';
        final ph = soil is Map ? soil['ph_level'] : null;
        final temp = weather is Map ? weather['temperature_c'] : null;
        final range = info['ph_range'];
        final temperatures = info['temperature_range_c'];
        cards.add(_option(
            ml ? (_names[id] ?? name) : name,
            id,
            const {},
            false,
            [
              ml
                  ? '$region $window നടീൽ സമയത്തിന് യോജിക്കുന്നു.'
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
              if (info['notes'] != null) '${info['notes']}',
              if (info['source'] != null)
                '${info['source']} · ${info['as_of'] ?? ''}',
            ]));
      }
    }
    if (!financial && telemetry is! Map) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(ml ? 'മറ്റ് വിളകൾ' : 'Alternative crops',
          style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17)),
      const SizedBox(height: 6),
      if (cards.isEmpty)
        Text(ml
            ? 'ഇപ്പോൾ മറ്റൊരു വിള നിർദേശിക്കാൻ വിവരങ്ങൾ പോരാ.'
            : 'No other crop matches the available planting windows and field checks. Review your location and season.')
      else ...[
        if (!financial)
          Text(ml
              ? 'കാലാവസ്ഥ അനുസരിച്ചുള്ള സാധ്യതകൾ മാത്രം. ലാഭം സ്ഥിരീകരിച്ചിട്ടില്ല.'
              : 'Seasonal options only. Profit is unverified. Check irrigation and local conditions before planting.'),
        ...cards.take(3),
        if (cards.length > 3)
          ExpansionTile(
              key: const PageStorageKey('more-seasonal-crops'),
              title: Text(ml ? 'കൂടുതൽ വിളകൾ' : 'More crops'),
              children: cards.skip(3).toList()),
      ]
    ]);
  }

  Widget _option(
          String name, String id, Map row, bool best, List<String> reasons) =>
      Card(
          key: ValueKey(id),
          color: const Color(0xfff2f8f3),
          margin: const EdgeInsets.only(top: 10),
          child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(name,
                        style: const TextStyle(
                            fontWeight: FontWeight.bold,
                            fontSize: 16,
                            color: Color(0xff164830))),
                    for (final reason
                        in reasons.where((s) => s.trim().isNotEmpty))
                      Padding(
                          padding: const EdgeInsets.only(top: 4),
                          child: Text(reason,
                              style: const TextStyle(
                                  color: Color(0xff284438), height: 1.35))),
                    CropReason(
                        key: ObjectKey(status),
                        name: name,
                        id: id,
                        status: status,
                        item: row,
                        best: best,
                        ml: ml),
                    if (onAsk != null)
                      TextButton(
                          onPressed: () => onAsk!(name),
                          child: Text(
                              ml ? 'കൂടുതൽ ചോദിക്കുക' : 'Ask about $name')),
                  ])));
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

import 'package:flutter/material.dart';
import '../services/planting_cycle.dart';
import '../services/tts_service.dart';
import '../utils/district_returns.dart';

String pastResult(DistrictReturn row, num acres, bool ml) {
  final net = row.net(acres);
  final amount = net.abs();
  if (net == 0) return ml ? 'ലാഭമോ നഷ്ടമോ ഇല്ല' : 'Break-even';
  return ml
      ? '$amount രൂപ ${net > 0 ? "ലാഭം" : "നഷ്ടം"}'
      : '${net > 0 ? "Gain" : "Loss"} ₹$amount';
}

String? spokenHistory(String id, num? acres, bool ml) {
  if (acres == null) return null;
  final rows = palakkadReturns.where((r) => r.id == id);
  if (rows.isEmpty) return null;
  final label = ml
      ? 'പാലക്കാട് 2023–24 ലെ കണക്ക്. ${acres.toStringAsFixed(2)} ഏക്കറിൽ എല്ലാ ചെലവും കഴിഞ്ഞ്'
      : 'Palakkad 2023–24, after full costs on ${acres.toStringAsFixed(2)} acres.';
  final figures =
      rows.map((r) => '${r.name(ml)} ${pastResult(r, acres, ml)}').join('. ');
  return '$label $figures. ${ml ? "ഇത്തവണ തുക മാറാം." : "This year can differ."}';
}

class DistrictReturnsCard extends StatelessWidget {
  final num acres;
  final bool ml;
  final int month;
  final String? current, focus;
  final Map excluded;
  const DistrictReturnsCard(
      {super.key,
      required this.acres,
      required this.ml,
      required this.month,
      required this.current,
      required this.focus,
      required this.excluded});

  @override
  Widget build(BuildContext context) {
    final groups = <String, List<DistrictReturn>>{};
    for (final r in palakkadReturns) {
      if (sameCrop(current, r.id, r.en) ||
          sameCrop(current, r.id, r.ml) ||
          excluded.containsKey(r.id)) {
        continue;
      }
      (groups[r.id] ??= []).add(r);
    }
    if (groups.isEmpty) return const SizedBox.shrink();
    final windows =
        groups.keys.where((id) => inKeralaWindow(id, month)).toList();
    final ids = <String>{
      if (groups.containsKey(focus)) focus!,
      ...windows,
      ...groups.keys
    };
    final area = acres.toStringAsFixed(2);
    final heading = ml
        ? 'പാലക്കാട് · പഴയ ലാഭവും നഷ്ടവും'
        : 'Palakkad · Past gains and losses';
    final contextNote = ml
        ? '2023–24 ലെ ജില്ലാ കണക്ക് $area ഏക്കറിന്. വീട്ടുകാരുടെ പണിക്കൂലിയും ഭൂമിയുടെയും മൂലധനത്തിന്റെയും പലിശയും ചെലവിൽ ഉൾപ്പെടും. ഇത്തവണ കിട്ടുന്ന തുകയല്ല.'
        : '2023–24 district results scaled to $area acres. Costs include family work and interest on land and capital. Future returns can differ.';
    String summary(String id) => groups[id]!
        .map((r) => '${r.name(ml)} — ${pastResult(r, acres, ml)}')
        .join('. ');
    Widget hear(String words) => IconButton(
        tooltip: ml ? 'കേൾക്കാം' : 'Listen',
        icon: const Icon(Icons.volume_up),
        onPressed: () => TTSService.speak(words, language: ml ? 'ml' : 'en'));
    final options = windows
        .map((id) => ml ? groups[id]!.first.ml : groups[id]!.first.en)
        .join(', ');
    final windowNote = ml
        ? 'ഈ മാസം നടാൻ പറ്റിയ സമയം. $options. കേരള കാർഷിക സർവകലാശാലയുടെ പൊതുവായ നിർദേശം. മണ്ണും വെള്ളവും വിൽപ്പന സൗകര്യവും ആദ്യം പരിശോധിക്കുക.'
        : 'KAU planting calendar this month — $options. Check soil, water and a buyer before planting.';
    return Card(
        child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(heading, style: Theme.of(context).textTheme.titleMedium),
                  Text(contextNote),
                  if (groups.containsKey(focus))
                    Padding(
                        padding: const EdgeInsets.symmetric(vertical: 8),
                        child: Text(summary(focus!),
                            style:
                                const TextStyle(fontWeight: FontWeight.bold))),
                  if (windows.isNotEmpty) Text(windowNote),
                  OutlinedButton.icon(
                      onPressed: () => TTSService.speak(
                          [
                            contextNote,
                            if (groups.containsKey(focus)) summary(focus!),
                            if (windows.isNotEmpty) windowNote,
                            if (windows.isNotEmpty) summary(windows.first)
                          ].join('. '),
                          language: ml ? 'ml' : 'en'),
                      icon: const Icon(Icons.volume_up),
                      label: Text(ml
                          ? 'ലാഭവും നഷ്ടവും കേൾക്കാം'
                          : 'Hear gains and losses')),
                  ExpansionTile(
                      key: const PageStorageKey("district-returns"),
                      tilePadding: EdgeInsets.zero,
                      title: Text(ml
                          ? '${ids.length} വിളകളുടെ കണക്ക്'
                          : 'Compare ${ids.length} crops'),
                      children: [
                        Text(ml
                            ? 'വിളവെടുക്കാൻ വേണ്ട സമയം വ്യത്യസ്തമാണ്. മരവിളകളിൽ ആദ്യ വർഷത്തെ വരുമാനമായി കാണരുത്.'
                            : 'Growing times differ. Tree crop figures do not describe the first year.'),
                        for (final id in ids) ...[
                          Row(children: [
                            Expanded(
                                child: Text(
                                    ml
                                        ? groups[id]!.first.ml
                                        : groups[id]!.first.en,
                                    style: Theme.of(context)
                                        .textTheme
                                        .titleMedium)),
                            hear('$contextNote ${summary(id)}')
                          ]),
                          for (final r in groups[id]!)
                            ExpansionTile(
                                key: PageStorageKey('return-${r.costPage}'),
                                tilePadding: EdgeInsets.zero,
                                title: Text(pastResult(r, acres, ml),
                                    style: TextStyle(
                                        fontWeight: FontWeight.bold,
                                        color: r.net(acres) < 0
                                            ? Theme.of(context)
                                                .colorScheme
                                                .error
                                            : Theme.of(context)
                                                .colorScheme
                                                .primary)),
                                subtitle: r.season == null
                                    ? null
                                    : Text(r.name(ml).split(' · ').last),
                                children: [
                                  Text(
                                      '${ml ? "ഹെക്ടറിന് വിളയുടെ മൂല്യം" : "Value/ha"} ₹${r.output} · ${ml ? "ഹെക്ടറിന് ആകെ ചെലവ്" : "Full cost/ha"} ₹${r.cost} · DES PDF ${r.costPage}, ${r.outputPage}')
                                ]),
                          const Divider(),
                        ],
                        const Text(
                            'Kerala DES · Cost C · 2023–24\nhttps://ecostat.kerala.gov.in/storage/publications/1905.pdf'),
                      ])
                ])));
  }
}

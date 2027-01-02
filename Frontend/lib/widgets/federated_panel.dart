import 'package:flutter/material.dart';
import '../services/federated_sales.dart';
import '../utils/extra_income.dart';
import '../utils/federated_model.dart';

class FederatedPanel extends StatefulWidget {
  final FederatedSales sales;
  final int plot;
  final String? product, label;
  final bool ml;
  final ValueChanged<String> listen;
  final VoidCallback refresh;
  const FederatedPanel(
      {super.key,
      required this.sales,
      required this.plot,
      required this.product,
      required this.label,
      required this.ml,
      required this.listen,
      required this.refresh});
  @override
  State<FederatedPanel> createState() => _Panel();
}

class _Panel extends State<FederatedPanel> {
  String t(String en, String mal) => widget.ml ? mal : en;
  bool busy = false;
  bool details = false;
  String? message;
  Future<void> run(Future<String> Function() work) async {
    if (busy) return;
    setState(() {
      busy = true;
      message = null;
    });
    String result;
    try {
      result = await work();
    } catch (_) {
      result =
          t('Could not save. Try again.', 'സൂക്ഷിക്കാനായില്ല. വീണ്ടും നോക്കൂ.');
    }
    if (!mounted) return;
    setState(() {
      busy = false;
      message = result;
    });
    widget.refresh();
  }

  @override
  Widget build(BuildContext context) {
    final sales = widget.sales,
        enabled = sales.enabled,
        product = widget.product;
    final now = DateTime.now();
    final cached = sales.cached(now);
    final explanation = t(
        'Optional on this phone. New crop and extra income results train a district model from the next day. The phone adds random noise and sends model changes with your account and product. The server could infer information. Harvest uploads are separate. Turning off clears this training copy and stops future sharing. Sent updates cannot be removed.',
        'താൽപര്യമുണ്ടെങ്കിൽ മാത്രം. പുതിയ വിളയുടെയും അധിക വരുമാനത്തിന്റെയും ഫലങ്ങൾ അടുത്ത ദിവസം മുതൽ ഈ ഫോണിൽ പഠിക്കാൻ ഉപയോഗിക്കും. ചെറിയ മാറ്റങ്ങൾ വരുത്തി പഠിച്ച കണക്കുകൾ അക്കൗണ്ടും ഉൽപ്പന്നവും സഹിതം അയക്കും. അതിൽ നിന്ന് വിവരം അനുമാനിക്കാം. വിളവിന്റെ തൂക്കം അയയ്ക്കുന്നത് വേറെയാണ്. നിർത്തിയാൽ ഫോണിലെ പഠനപകർപ്പ് നീക്കും. അയച്ചത് തിരിച്ചെടുക്കാൻ കഴിയില്ല.');
    final saved =
        product == null ? null : sales.today(widget.plot, product, now);
    final published = cached?.models.values
            .where((m) => m.signal(saleDay(now)) != null)
            .length ??
        0;
    final status = published == 0
        ? t('Waiting for 20 farms per product in ${sales.district}.',
            '${sales.district} ജില്ലയിൽ ഓരോ ഉൽപ്പന്നത്തിനും 20 കൃഷിയിടങ്ങൾ വേണം.')
        : t('District models available for $published products. Last checked ${cached!.day.toIso8601String().substring(0, 10)}.',
            '$published ഉൽപ്പന്നങ്ങൾക്ക് ജില്ലാ പഠനഫലം ലഭ്യമാണ്. അവസാനം നോക്കിയത് ${cached.day.toIso8601String().substring(0, 10)}.');
    final ask = t(
        'After all costs, how did selling ${widget.label} go today? Tap again to undo today’s result.',
        'എല്ലാ ചെലവും കഴിഞ്ഞ് ഇന്ന് ${widget.label} വിറ്റതിന്റെ ഫലം എന്താണ്? നീക്കാൻ വീണ്ടും തൊടൂ.');
    return ExpansionTile(
        key: const PageStorageKey<String>('federated-panel'),
        leading: Icon(enabled ? Icons.groups : Icons.groups_outlined),
        title:
            Text(t('Learn with nearby farms', 'അടുത്ത കർഷകരോടൊപ്പം പഠിക്കാം')),
        subtitle: enabled ? Text(t('Sharing on', 'പങ്കിടുന്നു')) : null,
        children: [
          if (enabled && saleCrops.contains(product)) ...[
            Row(children: [
              Expanded(child: Text(ask)),
              IconButton(
                  tooltip: t('Listen', 'കേൾക്കാം'),
                  onPressed: () => widget.listen(ask),
                  icon: const Icon(Icons.volume_up))
            ]),
            Wrap(spacing: 5, children: [
              for (final item in [
                (ExtraResult.gain, Icons.trending_up, t('Gained', 'മിച്ചം')),
                (ExtraResult.loss, Icons.trending_down, t('Lost', 'നഷ്ടം')),
                (
                  ExtraResult.noBuyer,
                  Icons.store_outlined,
                  t('No buyer', 'ആളില്ല')
                )
              ])
                ChoiceChip(
                    key: ValueKey('sale-${item.$1.name}'),
                    label: Text(item.$3),
                    avatar: Icon(item.$2, size: 18),
                    selected: saved == item.$1,
                    onSelected: busy
                        ? null
                        : (v) => run(() async {
                              if (!await sales.record(widget.plot, product!,
                                  v ? item.$1 : null, DateTime.now())) {
                                throw StateError('save');
                              }
                              return v
                                  ? t('Saved on this phone.',
                                      'ഈ ഫോണിൽ സൂക്ഷിച്ചു.')
                                  : t('Removed.', 'നീക്കി.');
                            }))
            ])
          ],
          if (enabled)
            Row(children: [
              Expanded(child: Text(status)),
              IconButton(
                  tooltip: t('Listen', 'കേൾക്കാം'),
                  icon: const Icon(Icons.volume_up),
                  onPressed: () => widget.listen(status))
            ]),
          if (message != null) Text(message!),
          if (busy) const LinearProgressIndicator(),
          if (enabled)
            OutlinedButton.icon(
                onPressed: busy
                    ? null
                    : () => run(() async =>
                        switch (await sales.sync(DateTime.now(), force: true)) {
                          SyncResult.offline => t('Could not sync. Try later.',
                              'ഇപ്പോൾ ബന്ധപ്പെടാനായില്ല. പിന്നീട് നോക്കൂ.'),
                          SyncResult.submitted =>
                            t('Model update received.', 'പഠനഫലം അയച്ചു.'),
                          SyncResult.ready => t('Checked. No update due.',
                              'പരിശോധിച്ചു. ഇപ്പോൾ അയയ്ക്കാനില്ല.'),
                          _ => t('No new update.', 'പുതിയ വിവരമില്ല.')
                        }),
                icon: const Icon(Icons.sync),
                label: Text(t('Sync now', 'ഇപ്പോൾ പുതുക്കൂ'))),
          if (enabled)
            TextButton.icon(
                onPressed: () => setState(() => details = !details),
                icon: Icon(details ? Icons.expand_less : Icons.info_outline),
                label: Text(t('What is shared?', 'എന്താണ് പങ്കിടുന്നത്?'))),
          if (!enabled || details)
            Row(children: [
              Expanded(child: Text(explanation)),
              IconButton(
                  tooltip: t('Listen', 'കേൾക്കാം'),
                  icon: const Icon(Icons.volume_up),
                  onPressed: () => widget.listen(explanation))
            ]),
          OutlinedButton(
              key: const Key('federated-consent'),
              onPressed: busy
                  ? null
                  : () => run(() async {
                        if (!await sales.consent(!enabled)) {
                          throw StateError('consent');
                        }
                        return enabled
                            ? t('Sharing stopped.', 'പങ്കിടൽ നിർത്തി.')
                            : t('Sharing enabled on this phone.',
                                'ഈ ഫോണിൽ പങ്കിടൽ തുടങ്ങി.');
                      }),
              child: Text(enabled
                  ? t('Stop sharing', 'പങ്കിടൽ നിർത്തൂ')
                  : t('I agree to share model updates',
                      'പഠിച്ച കണക്കുകൾ പങ്കിടാൻ സമ്മതിക്കുന്നു')))
        ]);
  }
}

import 'package:flutter/material.dart';
import '../utils/extra_income.dart';

class ExtraIncomeCard extends StatelessWidget {
  final List<ExtraIdea> ideas;
  final bool ml;
  final ValueChanged<String> listen;
  final ValueChanged<ExtraKind> check;
  final void Function(ExtraIdea, ExtraResult?)? record;
  const ExtraIncomeCard(
      {super.key,
      required this.ideas,
      required this.ml,
      required this.listen,
      required this.check,
      this.record});

  @override
  Widget build(BuildContext context) {
    if (ideas.isEmpty) return const SizedBox.shrink();
    String t(String en, String mal) => ml ? mal : en;
    final lead = ideas.first;
    Widget checkOffer(ExtraIdea idea) => OutlinedButton.icon(
        key: ValueKey('try-${idea.kind.name}'),
        onPressed: () => check(idea.kind),
        icon: const Icon(Icons.mic),
        label: Text(idea == lead
            ? t('Check extra income', 'കണക്ക് നോക്കാം')
            : t('Check extra income • ${idea.name}',
                'കണക്ക് നോക്കാം • ${idea.name}')));
    Widget details(ExtraIdea idea) {
      final saved = idea.history.days[idea.history.today];
      final why = [
        if (idea == lead) extraOrderReason(ideas, ml),
        idea.explanation(ml)
      ].whereType<String>().join(' ');
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (idea != ideas.first) ...[
          const Divider(),
          Text(idea.name, style: Theme.of(context).textTheme.titleMedium),
          Text(idea.action),
        ],
        Row(children: [
          Expanded(child: Text(why)),
          IconButton(
              tooltip: t('Listen', 'കേൾക്കാം'),
              icon: const Icon(Icons.volume_up_outlined),
              onPressed: () => listen('${idea.name}. ${idea.action} $why')),
        ]),
        Text(idea.source, style: Theme.of(context).textTheme.bodySmall),
        if (idea.blocked)
          Text(t(
              'Confirm reliable irrigation for this plot before comparing fish income.',
              'മീൻ കൃഷിയുടെ കണക്ക് നോക്കാൻ ആദ്യം ജലലഭ്യത ഉറപ്പാക്കൂ.'))
        else ...[
          if (idea != lead) checkOffer(idea),
          if (record != null)
            ExpansionTile(
                key: PageStorageKey<String>('record-${idea.kind.name}'),
                tilePadding: EdgeInsets.zero,
                leading: const Icon(Icons.history),
                title:
                    Text(t('What happened today?', 'ഇന്ന് എന്ത് സംഭവിച്ചു?')),
                children: [
                  Text(t(
                      'Tap the actual result. This phone uses it to order ideas for this plot. Tap again to undo.',
                      'ഇന്നത്തെ ഫലം തൊടൂ. ഈ ഫോണിൽ ഈ സ്ഥലത്തെ നിർദേശങ്ങളുടെ ക്രമം മാറ്റാൻ ഇത് ഉപയോഗിക്കും. നീക്കാൻ വീണ്ടും തൊടൂ.')),
                  Wrap(spacing: 6, children: [
                    for (final choice in [
                      (
                        ExtraResult.gain,
                        Icons.trending_up,
                        t('Gained', 'മിച്ചം')
                      ),
                      (
                        ExtraResult.loss,
                        Icons.trending_down,
                        t('Lost', 'നഷ്ടം')
                      ),
                      (
                        ExtraResult.noBuyer,
                        Icons.store_outlined,
                        t('No buyer', 'ആളില്ല')
                      )
                    ])
                      ChoiceChip(
                          key: ValueKey('${idea.kind.name}-${choice.$1.name}'),
                          selected: saved == choice.$1.name,
                          avatar: Icon(choice.$2, size: 18),
                          label: Text(choice.$3),
                          onSelected: (v) =>
                              record!(idea, v ? choice.$1 : null)),
                  ])
                ]),
        ]
      ]);
    }

    return Padding(
        key: const Key('extra-income-card'),
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Material(
            color: const Color(0xffedf6ea),
            borderRadius: BorderRadius.circular(16),
            child: Padding(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Row(children: [
                        const Icon(Icons.add_business_outlined,
                            color: Color(0xff165b31)),
                        const SizedBox(width: 8),
                        Expanded(
                            child: Text(
                                t('Extra income • ${lead.name}',
                                    'അധിക വരുമാനം • ${lead.name}'),
                                key: const Key('extra-lead'),
                                style:
                                    Theme.of(context).textTheme.titleMedium)),
                        IconButton(
                            onPressed: () =>
                                listen('${lead.name}. ${lead.action}'),
                            tooltip: t('Listen', 'കേൾക്കാം'),
                            icon: const Icon(Icons.volume_up)),
                      ]),
                      Text(lead.action),
                      if (!lead.blocked) checkOffer(lead),
                      ExpansionTile(
                          key: const PageStorageKey<String>('extra-details'),
                          tilePadding: EdgeInsets.zero,
                          title: Text(t('Why and other options',
                              'കാരണവും മറ്റു വഴികളും')),
                          children: [
                            for (final idea in ideas)
                              KeyedSubtree(
                                  key: ValueKey(idea.kind),
                                  child: details(idea)),
                          ])
                    ]))));
  }
}

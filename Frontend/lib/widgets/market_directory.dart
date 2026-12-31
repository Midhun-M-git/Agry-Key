import 'package:flutter/material.dart';
import '../services/market_service.dart';
import '../services/tts_service.dart';
import 'voice_text_field.dart';

class MarketDirectory extends StatefulWidget {
  static const kerala = {
    'Palakkad': 'പാലക്കാട്',
    'Thrissur': 'തൃശ്ശൂർ',
    'Ernakulam': 'എറണാകുളം',
    'Malappuram': 'മലപ്പുറം',
    'Kozhikode': 'കോഴിക്കോട്',
    'Wayanad': 'വയനാട്',
    'Kannur': 'കണ്ണൂർ',
    'Kasaragod': 'കാസർഗോഡ്',
    'Idukki': 'ഇടുക്കി',
    'Kottayam': 'കോട്ടയം',
    'Alappuzha': 'ആലപ്പുഴ',
    'Pathanamthitta': 'പത്തനംതിട്ട',
    'Kollam': 'കൊല്ലം',
    'Thiruvananthapuram': 'തിരുവനന്തപുരം',
  };
  final bool ml;
  const MarketDirectory({super.key, required this.ml});
  @override
  State<MarketDirectory> createState() => _MarketDirectoryState();
}

class _MarketDirectoryState extends State<MarketDirectory> {
  final _search = TextEditingController();
  var _reports = const MarketService().directory();
  String _query = '';
  void _filter(String words) =>
      setState(() => _query = words.trim().toLowerCase());
  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ml = widget.ml;
    return Scaffold(
        appBar: AppBar(
            title: Text(ml ? 'ഇന്ത്യയിലെ വിപണികൾ' : 'Markets across India')),
        body: SafeArea(
            child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Column(children: [
                  VoiceTextField(
                      controller: _search,
                      hintText: ml
                          ? 'ജില്ല അല്ലെങ്കിൽ സംസ്ഥാനം'
                          : 'District or state',
                      onChanged: _filter,
                      onVoiceSubmitted: _filter,
                      onSubmitted: _filter),
                  Expanded(
                      child: FutureBuilder(
                          future: _reports,
                          builder: (context, snapshot) {
                            if (snapshot.connectionState !=
                                ConnectionState.done) {
                              return const Center(
                                  child: CircularProgressIndicator());
                            }
                            final data = snapshot.data;
                            final rows = data?.rows
                                    .where((r) =>
                                        ('${r.district} ${r.state}')
                                            .toLowerCase()
                                            .contains(_query) ||
                                        (r.state == 'Kerala' &&
                                            ('${MarketDirectory.kerala[r.district] ?? ""} കേരളം')
                                                .contains(_query)))
                                    .toList() ??
                                [];
                            if (rows.isEmpty) {
                              return Center(
                                  child: TextButton.icon(
                                      onPressed: () => setState(() {
                                            _query = '';
                                            _search.clear();
                                            _reports = const MarketService()
                                                .directory();
                                          }),
                                      icon: const Icon(Icons.refresh),
                                      label: Text(snapshot.hasError
                                          ? ml
                                              ? 'ബന്ധപ്പെടാനായില്ല. വീണ്ടും ശ്രമിക്കൂ'
                                              : 'Could not connect. Retry'
                                          : ml
                                              ? 'റിപ്പോർട്ടില്ല. വീണ്ടും തിരയൂ'
                                              : 'No recent report found. Search again')));
                            }
                            final today = MarketPrice.indiaTime(DateTime.now())
                                .toIso8601String()
                                .split('T')
                                .first;
                            return ListView.builder(
                                itemCount: rows.length + 1,
                                itemBuilder: (context, index) {
                                  if (index == 0) {
                                    return Padding(
                                        padding: const EdgeInsets.symmetric(
                                            vertical: 12),
                                        child: Text(
                                            '${data!.saved ? (ml ? "സൂക്ഷിച്ച പട്ടിക" : "Saved list") : "AGMARKNET"} · ${rows.length} ${ml ? "ജില്ലകൾ" : "districts"}'));
                                  }
                                  final row = rows[index - 1];
                                  final date = row.latest == today
                                      ? (ml ? 'ഇന്ന്' : 'Today')
                                      : row.latest;
                                  final detail = ml
                                      ? '$date · ${row.markets} വിപണി · ${row.commodities} ഇനം'
                                      : '$date · ${row.markets} markets · ${row.commodities} items';
                                  final place = ml && row.state == 'Kerala'
                                      ? '${MarketDirectory.kerala[row.district] ?? row.district}, കേരളം'
                                      : '${row.district}, ${row.state}';
                                  return ListTile(
                                      contentPadding: EdgeInsets.zero,
                                      title: Text(place),
                                      subtitle: Text(detail),
                                      leading: IconButton(
                                          tooltip: ml ? 'കേൾക്കൂ' : 'Listen',
                                          icon: const Icon(
                                              Icons.volume_up_outlined),
                                          onPressed: () => TTSService.speak(
                                              '$place. $detail')),
                                      trailing: const Icon(Icons.chevron_right),
                                      onTap: () => Navigator.pop(context, row));
                                });
                          }))
                ]))));
  }
}

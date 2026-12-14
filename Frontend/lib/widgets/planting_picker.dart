import 'package:flutter/material.dart';
import '../services/planting_cycle.dart';

class PlantingPicker extends StatefulWidget {
  final Map<String, String> options;
  final bool ml;
  final String initial;
  const PlantingPicker(
      {this.initial = "", super.key, required this.options, required this.ml});
  @override
  State<PlantingPicker> createState() => _PlantingPickerState();
}

class _PlantingPickerState extends State<PlantingPicker> {
  late String query = widget.initial;
  @override
  Widget build(BuildContext context) {
    final ml = widget.ml;
    final matches = widget.options.entries.where((e) => [e.key, e.value]
        .any((s) => s.toLowerCase().contains(query.toLowerCase())));
    return SafeArea(
        child: Padding(
            padding: EdgeInsets.fromLTRB(
                16, 16, 16, MediaQuery.viewInsetsOf(context).bottom),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Text(ml ? 'ഏത് വിള നട്ടു?' : 'What did you plant?',
                  style: Theme.of(context).textTheme.titleLarge),
              TextFormField(
                  initialValue: widget.initial,
                  decoration: InputDecoration(
                      labelText:
                          ml ? 'വിള തിരയുക' : 'Search or enter your crop'),
                  onChanged: (s) => setState(() => query = s.trim())),
              Flexible(
                  child: ListView(shrinkWrap: true, children: [
                for (final e in matches)
                  ListTile(
                      title: Text(e.value),
                      onTap: () => Navigator.pop(context, e.key)),
                if (query.isNotEmpty &&
                    !matches.any((e) => sameCrop(query, e.key, e.value)))
                  ListTile(
                      title: Text(
                          ml ? 'രേഖപ്പെടുത്തുക: $query' : 'Record “$query”'),
                      onTap: () => Navigator.pop(context, query)),
              ]))
            ])));
  }
}

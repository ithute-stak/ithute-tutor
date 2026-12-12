import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

const districtTiles = <String, (int, int)>{
  'Botha-Bothe': (2, 0),
  'Leribe': (1, 1),
  'Mokhotlong': (3, 1),
  'Berea': (0, 2),
  'Thaba-Tseka': (2, 2),
  'Maseru': (0, 3),
  'Mafeteng': (0, 4),
  "Qacha's Nek": (2, 4),
  "Mohale's Hoek": (1, 5),
  'Quthing': (2, 6),
};

class DistrictSelectionBloc extends Bloc<DistrictTapped, String?> {
  DistrictSelectionBloc() : super(null) {
    on<DistrictTapped>((e, emit) => emit(state == e.name ? null : e.name));
  }
}

class DistrictTapped {
  const DistrictTapped(this.name);
  final String name;
}

class DistrictHeatmap extends StatelessWidget {
  const DistrictHeatmap({super.key, required this.counts});
  final Map<String, dynamic> counts;
  int count(String district) => (counts[district] as num?)?.toInt() ?? 0;
  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (_) => DistrictSelectionBloc(),
        child: BlocBuilder<DistrictSelectionBloc, String?>(builder: (context, selected) {
          final total = districtTiles.keys.fold<int>(0, (sum, d) => sum + count(d));
          final peak =
              districtTiles.keys.fold<int>(0, (max, d) => count(d) > max ? count(d) : max);
          final theme = Theme.of(context);
          final bloc = context.read<DistrictSelectionBloc>();
          return Card(
              child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    const Text('Lesotho district demand',
                        style: TextStyle(fontSize: 24, fontWeight: FontWeight.bold)),
                    Text('$total survey responses · select a district to explore'),
                    const Text(
                        'Schematic tile map, not geographic boundaries or population-adjusted demand.'),
                    const SizedBox(height: 12),
                    LayoutBuilder(builder: (context, c) {
                      final width = c.maxWidth > 650 ? 650.0 : c.maxWidth;
                      final tile = (width - 12) / 4;
                      final h = tile < 75 ? 68.0 : 82.0;
                      return Center(
                          child: SizedBox(
                              width: width,
                              height: h * 7 + 24,
                              child: Stack(children: [
                                for (final entry in districtTiles.entries)
                                  Positioned(
                                    left: entry.value.$1 * (tile + 4),
                                    top: entry.value.$2 * (h + 4),
                                    width: tile,
                                    height: h,
                                    child: Semantics(
                                        button: true,
                                        selected: selected == entry.key,
                                        label: '${entry.key}: ${count(entry.key)} responses',
                                        child: InkWell(
                                          borderRadius: BorderRadius.circular(10),
                                          onTap: () => bloc.add(DistrictTapped(entry.key)),
                                          child: AnimatedContainer(
                                            duration: const Duration(milliseconds: 200),
                                            padding: const EdgeInsets.all(3),
                                            decoration: BoxDecoration(
                                                color: Color.lerp(
                                                    theme.colorScheme.surfaceContainerHighest,
                                                    const Color(0xff087f75),
                                                    peak == 0 ? 0 : count(entry.key) / peak),
                                                borderRadius: BorderRadius.circular(10),
                                                border: Border.all(
                                                    color: selected == entry.key
                                                        ? theme.colorScheme.primary
                                                        : theme.colorScheme.outlineVariant,
                                                    width: selected == entry.key ? 3 : 1)),
                                            child: Center(
                                                child: Column(
                                                    mainAxisSize: MainAxisSize.min,
                                                    children: [
                                                  Text(entry.key,
                                                      textAlign: TextAlign.center,
                                                      maxLines: 2,
                                                      style: TextStyle(
                                                          fontSize: tile < 70 ? 9 : 12,
                                                          fontWeight: FontWeight.w600,
                                                          color: peak > 0 &&
                                                                  count(entry.key) / peak > 0.65
                                                              ? Colors.white
                                                              : theme.colorScheme.onSurface)),
                                                  Text('${count(entry.key)}',
                                                      style: TextStyle(
                                                          fontSize: 16,
                                                          fontWeight: FontWeight.bold,
                                                          color: peak > 0 &&
                                                                  count(entry.key) / peak > 0.65
                                                              ? Colors.white
                                                              : theme.colorScheme.onSurface)),
                                                ])),
                                          ),
                                        )),
                                  ),
                              ])));
                    }),
                    const SizedBox(height: 12),
                    if (selected != null)
                      Semantics(
                          liveRegion: true,
                          child: Text(
                              '$selected: ${count(selected)} responses · ${total == 0 ? '0' : (100 * count(selected) / total).toStringAsFixed(1)}% of surveyed demand',
                              style: const TextStyle(fontWeight: FontWeight.bold)))
                    else
                      const Text('Choose a district to see its share of the survey.'),
                    const SizedBox(height: 8),
                    const Text(
                        'Low → high response count. Zero means no recorded responses, not no market demand.'),
                    if (total == 0) const Text('No survey responses yet.'),
                  ])));
        }),
      );
}

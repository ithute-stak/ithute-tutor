import 'package:flutter/material.dart';
import '../../core/theme/ithute_theme.dart';
import 'panel.dart';

/// A ranked count, rather than a completion percentage.
/// All labels and exact values stay visible, including at narrow widths.
class RankingCard extends StatelessWidget {
  const RankingCard({
    super.key,
    required this.title,
    required this.values,
    this.chronological = false,
  });

  final String title;
  final Map<String, dynamic> values;
  final bool chronological;

  @override
  Widget build(BuildContext context) {
    final entries = values.entries.where((entry) => entry.value is num).toList()
      ..sort(
        (a, b) => chronological
            ? a.key.compareTo(b.key)
            : (b.value as num).compareTo(a.value as num),
      );
    final max = entries.fold<double>(
      1,
      (largest, entry) => (entry.value as num) > largest
          ? (entry.value as num).toDouble()
          : largest,
    );
    return IthutePanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            title,
            style: const TextStyle(
              fontSize: 18,
              fontWeight: FontWeight.w800,
              color: ink,
            ),
          ),
          const SizedBox(height: 4),
          const Text(
            'Number of responses',
            style: TextStyle(color: muted, fontSize: 12),
          ),
          const SizedBox(height: 20),
          if (entries.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 20),
              child: Text('No responses yet.', style: TextStyle(color: muted)),
            ),
          for (var i = 0; i < entries.length; i++) ...[
            Row(
              children: [
                Expanded(
                  child: Text(
                    entries[i].key,
                    style: const TextStyle(
                      fontWeight: FontWeight.w500,
                      color: ink,
                    ),
                  ),
                ),
                const SizedBox(width: 12),
                Text(
                  entries[i].value.toString(),
                  style: const TextStyle(
                    fontWeight: FontWeight.w800,
                    color: ink,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 7),
            Semantics(
              label: '${entries[i].key}: ${entries[i].value} responses',
              child: LayoutBuilder(
                builder: (context, c) {
                  return Container(
                    height: 10,
                    decoration: BoxDecoration(
                      color: const Color(0xffedf3f1),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    alignment: Alignment.centerLeft,
                    child: TweenAnimationBuilder<double>(
                      duration: MediaQuery.disableAnimationsOf(context)
                          ? Duration.zero
                          : const Duration(milliseconds: 360),
                      tween: Tween(
                        begin: 0,
                        end: ((entries[i].value as num) / max)
                            .clamp(0.0, 1.0)
                            .toDouble(),
                      ),
                      builder: (context, fraction, child) => Container(
                        width: c.maxWidth * fraction,
                        height: 10,
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(8),
                          gradient: LinearGradient(
                            colors: i == 0
                                ? const [Color(0xff087f75), Color(0xff27aa94)]
                                : const [Color(0xff70b8ae), Color(0xffa4d9ce)],
                          ),
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
            if (i < entries.length - 1) const SizedBox(height: 16),
          ],
        ],
      ),
    );
  }
}

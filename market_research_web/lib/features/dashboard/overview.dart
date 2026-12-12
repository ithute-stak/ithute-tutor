import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter/material.dart';
import '../../shared/widgets/metric_card.dart';
import '../../shared/widgets/distribution_card.dart';
import '../../shared/widgets/ranking_card.dart';
import '../../shared/widgets/response_chart.dart';
import '../../core/theme/ithute_theme.dart';

class PeriodSelected {
  const PeriodSelected(this.period);
  final String period;
}

class TrendBloc extends Bloc<PeriodSelected, String> {
  TrendBloc() : super('daily') {
    on<PeriodSelected>((event, emit) => emit(event.period));
  }
}

class DashboardOverview extends StatelessWidget {
  const DashboardOverview({super.key, required this.data});
  final Map<String, dynamic> data;

  Map<String, dynamic> counts(String key) => Map<String, dynamic>.from(data[key] as Map? ?? {});

  @override
  Widget build(BuildContext context) {
    final ready = counts(
      'ready_campus',
    ).values.whereType<num>().fold<int>(0, (sum, v) => sum + v.toInt());
    final metrics = [
      MetricCard(
        label: 'Total responses',
        value: (data['total'] ?? 0).toString(),
        icon: Icons.poll_outlined,
        featured: true,
      ),
      MetricCard(
        label: 'Contact opt-ins',
        value: (data['contact_opt_ins'] ?? 0).toString(),
        icon: Icons.people_outline,
        accent: const Color(0xff4167b0),
      ),
      MetricCard(
        label: 'Ready for campus',
        value: ready.toString(),
        icon: Icons.school_outlined,
        accent: const Color(0xff996515),
      ),
      MetricCard(
        label: 'Districts reached',
        value: counts('district').length.toString(),
        icon: Icons.map_outlined,
        accent: const Color(0xff7954ae),
      ),
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LayoutBuilder(
          builder: (context, c) {
            final columns = c.maxWidth >= 900
                ? 4
                : c.maxWidth >= 350
                    ? 2
                    : 1;
            final width = (c.maxWidth - (columns - 1) * 12) / columns;
            return Wrap(
              spacing: 12,
              runSpacing: 12,
              children: [
                for (final metric in metrics) SizedBox(width: width, child: metric),
              ],
            );
          },
        ),
        const SizedBox(height: 12),
        const Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.info_outline, size: 16, color: muted),
            SizedBox(width: 8),
            Expanded(
              child: Text(
                'Self-reported survey responses, not verified enrolments.',
                style: TextStyle(color: muted, fontSize: 12),
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        BlocProvider(
            create: (_) => TrendBloc(),
            child: BlocBuilder<TrendBloc, String>(
                builder: (context, period) => ResponseChart(
                      values: Map<String, dynamic>.from(
                        (data['trends'] as Map?)?[period] as Map? ?? {},
                      ),
                      period: period,
                      onPeriodChanged: (value) =>
                          context.read<TrendBloc>().add(PeriodSelected(value)),
                    ))),
        const SizedBox(height: 16),
        LayoutBuilder(
          builder: (context, c) {
            final width = c.maxWidth >= 700 ? (c.maxWidth - 16) / 2 : c.maxWidth;
            return Wrap(
              spacing: 16,
              runSpacing: 16,
              children: [
                SizedBox(
                  width: width,
                  child: RankingCard(
                    title: 'Popular courses',
                    values: counts('courses'),
                  ),
                ),
                SizedBox(
                  width: width,
                  child: DistributionCard(
                    title: 'District demand',
                    values: counts('district'),
                  ),
                ),
              ],
            );
          },
        ),
      ],
    );
  }
}

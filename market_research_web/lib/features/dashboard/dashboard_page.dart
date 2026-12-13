import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'dashboard_bloc.dart';
import '../../core/theme/ithute_theme.dart';
import '../../core/layout/admin_sidebar.dart';
import '../../contact_panel.dart';
import '../../campus_ranking.dart';
import '../../site_assessment.dart';
import '../../district_heatmap.dart';
import '../../course_settings.dart';
import '../../intake_settings.dart';
import 'overview.dart';
import '../applications/applications_page.dart';
import '../administrators/administrators_page.dart';
import '../../shared/widgets/ranking_card.dart';
import '../../shared/widgets/panel.dart';

class Dashboard extends StatefulWidget {
  const Dashboard({super.key});
  @override
  State<Dashboard> createState() => _DashboardState();
}

class _DashboardState extends State<Dashboard> {
  void send(DashboardEvent event) => context.read<DashboardBloc>().add(event);
  Future<void> chooseDates() async {
    final now = DateTime.now();
    final range = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2020),
      lastDate: DateTime(now.year, now.month, now.day),
    );
    if (!mounted || range == null) return;
    final bloc = context.read<DashboardBloc>();
    String day(DateTime d) => d.toIso8601String().substring(0, 10);
    send(FiltersChanged({
      ...bloc.state.filters,
      'start': day(range.start),
      'end': day(range.end),
    }));
  }

  Widget filters(BuildContext context, DashboardState state) {
    final scope = state.filters;
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        OutlinedButton.icon(
          onPressed: state.loading ? null : chooseDates,
          icon: const Icon(Icons.date_range),
          label: Text(
            scope['start'] == null ? 'All dates' : "${scope['start']} – ${scope['end']}",
            textAlign: TextAlign.center,
          ),
        ),
        SizedBox(
          width: 220,
          child: DropdownButtonFormField<String>(
            key: ValueKey(scope['district']),
            initialValue: scope['district'] ?? '',
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Research district'),
            items: [
              const DropdownMenuItem(value: '', child: Text('All districts')),
              for (final d in ContactDirectory.districts)
                DropdownMenuItem(value: d, child: Text(d)),
            ],
            onChanged: state.loading
                ? null
                : (v) {
                    final next = {...scope};
                    if (v == null || v.isEmpty) {
                      next.remove('district');
                    } else {
                      next['district'] = v;
                    }
                    send(FiltersChanged(next));
                  },
          ),
        ),
        if (scope.isNotEmpty)
          TextButton(
            onPressed: state.loading ? null : () => send(const FiltersChanged({})),
            child: const Text('Clear filters'),
          ),
      ],
    );
  }

  final scroll = ScrollController();
  @override
  void dispose() {
    scroll.dispose();
    super.dispose();
  }

  Widget rankings(Map<String, dynamic> data, List<(String, String)> items) => LayoutBuilder(
        builder: (context, c) {
          final w = c.maxWidth >= 700 ? (c.maxWidth - 12) / 2 : c.maxWidth;
          return Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              for (final item in items)
                SizedBox(
                  width: w,
                  child: RankingCard(
                    title: item.$2,
                    values: Map<String, dynamic>.from(
                      data[item.$1] as Map? ?? {},
                    ),
                  ),
                ),
            ],
          );
        },
      );

  Widget section(Section selected, Map<String, dynamic> data) {
    switch (selected) {
      case Section.overview:
        return DashboardOverview(data: data);
      case Section.applications:
        return ApplicationsPage(openIntakes: () => send(const SectionSelected(Section.intakes)));
      case Section.intakes:
        return const IntakeSettings();
      case Section.districts:
        return Column(
          children: [
            DistrictHeatmap(
              counts: Map<String, dynamic>.from(data['district'] as Map? ?? {}),
            ),
            const SizedBox(height: 16),
            rankings(data, [('district', 'District demand')]),
          ],
        );
      case Section.courses:
        return rankings(data, [
          ('courses', 'Popular courses'),
          ('mode', 'Learning preference'),
          ('device', 'Device access'),
          ('internet', 'Internet access'),
        ]);
      case Section.interests:
        return rankings(data, [
          ('readiness', 'Enrolment readiness'),
          ('budget', 'Monthly tuition'),
          ('schedule', 'Schedule'),
        ]);
      case Section.campus:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            rankings(data, [
              ('ready_campus', 'Ready to attend campus'),
              ('campus', 'Preferred physical campuses'),
            ]),
            const CampusRanking(),
            const SiteAssessmentPanel(),
          ],
        );
      case Section.contacts:
        return const ContactDirectory();
      case Section.administrators:
        return const AdministratorsPage();
      case Section.settings:
        return const CourseSettings();
      case Section.reports:
        return Wrap(
          spacing: 12,
          runSpacing: 8,
          children: [
            for (final kind in [Destination.pdf, Destination.xlsx])
              OutlinedButton.icon(
                icon: const Icon(Icons.download),
                label: Text('Download ${kind.name.toUpperCase()}'),
                onPressed: () => send(NavigationRequested(kind)),
              ),
          ],
        );
    }
  }

  @override
  Widget build(BuildContext context) => BlocConsumer<DashboardBloc, DashboardState>(
        listenWhen: (old, next) => old.section != next.section,
        listener: (_, __) {
          if (scroll.hasClients) scroll.jumpTo(0);
        },
        builder: (context, state) {
          final selected = state.section;
          final wide = MediaQuery.sizeOf(context).width >= desktopWidth;
          final (_, _, description) = selected.info;
          return Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (wide) const AdminSidebar() else const SizedBox.shrink(),
            if (wide) const VerticalDivider(width: 1) else const SizedBox.shrink(),
            Expanded(
                child: SingleChildScrollView(
              controller: scroll,
              padding: EdgeInsets.all(wide ? 28 : 14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text(selected.info.$1,
                    style: TextStyle(
                        fontSize: wide ? 30 : 25,
                        fontFamily: 'DM Sans',
                        fontWeight: FontWeight.w700,
                        color: ink)),
                const SizedBox(height: 4),
                Text(description, style: const TextStyle(color: muted)),
                if (!wide ||
                    defaultTargetPlatform == TargetPlatform.android ||
                    defaultTargetPlatform == TargetPlatform.iOS)
                  const Padding(
                      padding: EdgeInsets.only(top: 10),
                      child: Text('Read-only dashboard. Use a computer to make changes.',
                          style: TextStyle(color: muted, fontSize: 13))),
                const SizedBox(height: 22),
                if (selected.usesSummary) ...[
                  IthutePanel(padding: const EdgeInsets.all(12), child: filters(context, state)),
                  const SizedBox(height: 16),
                ],
                if (selected == Section.campus)
                  const Text(
                      'The charts use your filters. Campus recommendations and site assessments cover all dates.'),
                if (state.loading) const LinearProgressIndicator(),
                if (state.error != null)
                  IthutePanel(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(state.error!,
                        style: TextStyle(color: Theme.of(context).colorScheme.error)),
                    const SizedBox(height: 12),
                    OutlinedButton.icon(
                        onPressed: () => send(const RefreshRequested()),
                        icon: const Icon(Icons.refresh),
                        label: const Text('Try again')),
                  ])),
                if (state.summary != null)
                  KeyedSubtree(key: ValueKey(selected), child: section(selected, state.summary!)),
              ]),
            )),
          ]);
        },
      );
}

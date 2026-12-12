import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../core/theme/ithute_theme.dart';
import '../../research_bloc.dart';
import '../../shared/widgets/panel.dart';
import '../dashboard/dashboard_bloc.dart';
import '../dashboard/section_refresh.dart';
import 'application_data.dart';
import 'review_dialog.dart';
import 'review_widgets.dart';

class ApplicationsPage extends StatelessWidget {
  const ApplicationsPage({super.key, required this.openIntakes});
  final VoidCallback openIntakes;
  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (context) => ApplicationsBloc(ApplicationApi(context.read<ResearchRepository>()))
          ..add(const QueueRequested()),
        child: _Queue(openIntakes),
      );
}

class _Queue extends StatefulWidget {
  const _Queue(this.openIntakes);
  final VoidCallback openIntakes;
  @override
  State<_Queue> createState() => _QueueState();
}

class _QueueState extends State<_Queue> {
  final search = TextEditingController();
  Timer? timer;
  ApplicationsBloc get bloc => context.read<ApplicationsBloc>();
  @override
  void dispose() {
    timer?.cancel();
    search.dispose();
    super.dispose();
  }

  void clear() {
    timer?.cancel();
    search.clear();
    bloc.add(const QueueCleared());
  }

  void submit(String text) {
    timer?.cancel();
    bloc.add(QueueFiltered(search: text));
  }

  Future<void> open(ApplicationSummary item) async {
    final api = bloc.api;
    final action = await showDialog<ApplicationStatus>(
      context: context,
      barrierDismissible: false,
      builder: (_) => ReviewDialog(api: api, id: item.id),
    );
    if (!mounted) return;
    if (action != null)
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('${item.name} · ${action.label}')));
    bloc.add(const QueueRequested());
  }

  void pageTo(int offset) {
    bloc.add(QueueRequested(offset));
    Scrollable.ensureVisible(
      context,
      duration: MediaQuery.disableAnimationsOf(context)
          ? Duration.zero
          : const Duration(milliseconds: 220),
    );
  }

  @override
  Widget build(BuildContext context) => SectionRefresh(
      section: Section.applications,
      onRefresh: () => bloc.add(const QueueRequested()),
      child: BlocBuilder<ApplicationsBloc, QueueState>(
        builder: (context, state) {
          final page = state.page;
          final filtered = state.filtered;
          final options = page?.intakes ?? const <Json>[];
          final selection = options.where((i) => i['id'] == state.intake).firstOrNull;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              IthutePanel(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    LayoutBuilder(
                      builder: (context, c) {
                        final wide = c.maxWidth >= 700;
                        final field = TextField(
                          controller: search,
                          maxLength: 120,
                          textInputAction: TextInputAction.search,
                          onChanged: (v) {
                            timer?.cancel();
                            timer = Timer(const Duration(milliseconds: 350), () => submit(v));
                          },
                          onSubmitted: submit,
                          decoration: InputDecoration(
                            hintText: 'Name, phone or reference',
                            labelText: 'Search applications',
                            counterText: '',
                            prefixIcon: const Icon(Icons.search),
                            suffixIcon: IconButton(
                              tooltip: 'Clear search',
                              onPressed: () {
                                search.clear();
                                submit('');
                              },
                              icon: const Icon(Icons.close, size: 18),
                            ),
                          ),
                        );
                        final intake = DropdownButtonFormField<String>(
                          key: ValueKey(selection?['id'] ?? ''),
                          initialValue: selection?['id'] ?? '',
                          isExpanded: true,
                          decoration: const InputDecoration(labelText: 'Course intake'),
                          items: [
                            const DropdownMenuItem(value: '', child: Text('All intakes')),
                            for (final i in options)
                              DropdownMenuItem(
                                value: i['id'] as String,
                                child: Text(
                                  "${i['course']} · ${i['label']}",
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                          ],
                          onChanged: (id) => bloc.add(QueueFiltered(intakeId: id)),
                        );
                        if (wide)
                          return Row(children: [
                            Expanded(flex: 5, child: field),
                            const SizedBox(width: 12),
                            Expanded(flex: 4, child: intake),
                          ]);
                        return Column(children: [field, const SizedBox(height: 14), intake]);
                      },
                    ),
                    if (selection != null) ...[
                      const SizedBox(height: 16),
                      CapacityBar(IntakePlaces(selection)),
                    ],
                    if (page != null) ...[
                      const SizedBox(height: 14),
                      Wrap(
                        spacing: 8,
                        runSpacing: 6,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          for (final s in <ApplicationStatus?>[null, ...ApplicationStatus.values])
                            ChoiceChip(
                              label: Text(
                                "${s?.label ?? 'All'}  ${s == null ? page.all : page.counts[s.code] ?? 0}",
                              ),
                              labelStyle: TextStyle(
                                color: state.status == s ? Colors.white : s?.color ?? ink,
                                fontWeight: FontWeight.bold,
                                fontSize: 13,
                              ),
                              selectedColor: ink,
                              backgroundColor: canvas,
                              showCheckmark: false,
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(24),
                              ),
                              side: BorderSide.none,
                              selected: state.status == s,
                              onSelected: (_) => bloc.add(StatusSelected(s)),
                            ),
                          if (filtered)
                            TextButton(onPressed: clear, child: const Text('Clear filters')),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(height: 16),
              if (state.loading)
                const LinearProgressIndicator()
              else if (state.error != null)
                IthutePanel(
                  child: Column(
                    children: [
                      Text(state.error!),
                      TextButton(
                          onPressed: () => bloc.add(const QueueRequested()),
                          child: const Text('Try again')),
                    ],
                  ),
                )
              else if (page != null && page.items.isEmpty)
                IthutePanel(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 22),
                    child: Column(
                      children: [
                        const CircleAvatar(
                          backgroundColor: Color(0xffe1f4ef),
                          foregroundColor: teal,
                          radius: 30,
                          child: Icon(Icons.assignment_outlined, size: 30),
                        ),
                        const SizedBox(height: 14),
                        Text(
                          filtered ? 'No matching applications' : 'No applications yet',
                          textAlign: TextAlign.center,
                          style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 20),
                        ),
                        const SizedBox(height: 6),
                        Text(
                          filtered
                              ? 'Try a different search or clear the filters.'
                              : options.isEmpty
                                  ? 'Set up a course intake to start receiving applications.'
                                  : 'New submissions will appear here for review.',
                          textAlign: TextAlign.center,
                          style: const TextStyle(color: muted),
                        ),
                        if (filtered || options.isEmpty) ...[
                          const SizedBox(height: 14),
                          OutlinedButton(
                            onPressed: filtered ? clear : widget.openIntakes,
                            child: Text(
                              filtered ? 'Show all applications' : 'View course intakes',
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                )
              else if (page != null)
                IthutePanel(
                  padding: EdgeInsets.zero,
                  child: Column(
                    children: [
                      Padding(
                        padding: const EdgeInsets.all(16),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(
                                '${page.offset + 1}–${page.offset + page.items.length} of ${page.total}',
                                style: const TextStyle(fontWeight: FontWeight.bold),
                              ),
                            ),
                            const Text(
                              'Oldest first',
                              style: TextStyle(color: muted, fontSize: 13),
                            ),
                          ],
                        ),
                      ),
                      for (final item in page.items) ...[
                        const Divider(height: 1),
                        ApplicantRow(item: item, open: () => open(item)),
                      ],
                      if (page.total > pageSize)
                        Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            IconButton(
                              tooltip: 'Previous page',
                              onPressed:
                                  page.offset == 0 ? null : () => pageTo(page.offset - pageSize),
                              icon: const Icon(Icons.chevron_left),
                            ),
                            Text(
                              'Page ${page.offset ~/ pageSize + 1} of ${(page.total / pageSize).ceil()}',
                            ),
                            IconButton(
                              tooltip: 'Next page',
                              onPressed: page.offset + page.items.length >= page.total
                                  ? null
                                  : () => pageTo(page.offset + pageSize),
                              icon: const Icon(Icons.chevron_right),
                            ),
                          ],
                        ),
                    ],
                  ),
                ),
            ],
          );
        },
      ));
}

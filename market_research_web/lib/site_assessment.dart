import 'features/dashboard/dashboard_bloc.dart';
import 'features/dashboard/section_refresh.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';

sealed class SiteEvent {
  const SiteEvent();
}

class SitesRequested extends SiteEvent {
  const SitesRequested({this.fee, this.offset});
  final int? fee, offset;
}

class SiteSubmitted extends SiteEvent {
  const SiteSubmitted(this.payload);
  final Map<String, dynamic> payload;
}

class SiteBloc extends Bloc<SiteEvent, Map<String, dynamic>> {
  SiteBloc(this.repo) : super(const {}) {
    on<SiteEvent>(_handle);
  }
  final ResearchRepository repo;
  Future<void> _handle(SiteEvent event, Emitter<Map<String, dynamic>> emit) async {
    if (state['busy'] == true) return;
    final fee =
        event is SitesRequested && event.fee != null ? event.fee! : state['fee'] as int? ?? 400;
    final offset = event is SitesRequested ? event.offset ?? state['offset'] as int? ?? 0 : 0;
    final scope = {'fee': fee, 'offset': offset};
    emit({...scope, 'busy': true});
    if (event is SiteSubmitted) {
      try {
        await repo.saveSite(event.payload);
      } catch (_) {
        if (!emit.isDone)
          emit({
            ...scope,
            'error': 'Save could not be confirmed. Check existing assessments before retrying.'
          });
        return;
      }
    }
    if (emit.isDone) return;
    try {
      final result = await repo.get('sites?fee=$fee&offset=$offset');
      if (!emit.isDone) emit({...result, ...scope});
    } catch (_) {
      if (!emit.isDone) emit({...scope, 'error': 'Could not load assessments.'});
    }
  }
}

class SiteAssessmentPanel extends StatelessWidget {
  const SiteAssessmentPanel({super.key});
  @override
  Widget build(BuildContext context) => BlocProvider(
      create: (context) => SiteBloc(context.read<ResearchRepository>()),
      child: BlocBuilder<SiteBloc, Map<String, dynamic>>(builder: (context, s) {
        final bloc = context.read<SiteBloc>();
        final busy = s['busy'] == true;
        final fee = s['fee'] as int? ?? 400;
        final offset = s['offset'] as int? ?? 0;
        return SectionRefresh(
            section: Section.campus,
            onRefresh: () => bloc.add(const SitesRequested()),
            child: Card(
                child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                      const Text('Campus feasibility',
                          style: TextStyle(fontSize: 24, fontWeight: FontWeight.bold)),
                      const Text(
                          'Record real site visits and quotations. Break-even estimates assume full tuition collection and only the operating costs entered.'),
                      const SizedBox(height: 12),
                      Wrap(spacing: 8, runSpacing: 8, children: [
                        OutlinedButton(
                            onPressed: busy ? null : () => bloc.add(const SitesRequested()),
                            child: const Text('Load assessments')),
                        if (MediaQuery.sizeOf(context).width >= 900 &&
                            defaultTargetPlatform != TargetPlatform.android &&
                            defaultTargetPlatform != TargetPlatform.iOS)
                          FilledButton.icon(
                              onPressed: busy
                                  ? null
                                  : () async {
                                      final result = await showDialog<Map<String, dynamic>>(
                                          context: context, builder: (_) => const SiteForm());
                                      if (result != null && context.mounted)
                                        bloc.add(SiteSubmitted(result));
                                    },
                              icon: const Icon(Icons.add_location_alt_outlined),
                              label: const Text('Add site assessment')),
                      ]),
                      if (busy) const LinearProgressIndicator(),
                      if (s['error'] != null) Text(s['error'].toString()),
                      if (s.containsKey('items')) ...[
                        const SizedBox(height: 12),
                        DropdownButtonFormField<int>(
                            initialValue: fee,
                            decoration:
                                const InputDecoration(labelText: 'Monthly tuition scenario'),
                            items: [
                              for (final f in [200, 400, 600, 1000])
                                DropdownMenuItem(value: f, child: Text('M$f'))
                            ],
                            onChanged: (v) {
                              if (v != null) bloc.add(SitesRequested(fee: v, offset: 0));
                            }),
                        for (final item in s['items'] as List)
                          Card(
                              child: Padding(
                                  padding: const EdgeInsets.all(12),
                                  child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text("${item['site_name']} · ${item['campus']}",
                                            style: const TextStyle(fontWeight: FontWeight.bold)),
                                        Text(
                                            "Monthly cost: M${item['monthly_cost']} · Transport: ${item['transport_score']}/5"),
                                        Text(
                                            "Break-even: ${item['break_even_students']} students · Capacity: ${item['capacity']}"),
                                        Text(item['capacity_sufficient'] == true
                                            ? 'Capacity can cover entered costs'
                                            : 'Capacity cannot cover entered costs'),
                                        Text(
                                            "Observed: ${item['observed_on']} · ${item['evidence']}"),
                                      ]))),
                        if ((s['items'] as List).isEmpty)
                          const Text('No field assessments recorded.'),
                        Wrap(spacing: 8, children: [
                          OutlinedButton(
                              onPressed: offset > 0
                                  ? () => bloc.add(SitesRequested(fee: fee, offset: offset - 25))
                                  : null,
                              child: const Text('Previous')),
                          OutlinedButton(
                              onPressed: offset + 25 < (s['total'] as int)
                                  ? () => bloc.add(SitesRequested(fee: fee, offset: offset + 25))
                                  : null,
                              child: const Text('Next')),
                        ]),
                      ],
                    ]))));
      }));
}

class SiteForm extends StatefulWidget {
  const SiteForm({super.key});
  @override
  State<SiteForm> createState() => _SiteFormState();
}

class _SiteFormState extends State<SiteForm> {
  final form = GlobalKey<FormState>();
  final values = <String, dynamic>{'campus': 'Maseru', 'transport_score': 3};
  @override
  Widget build(BuildContext context) {
    Widget field(String key, String label, {int? min, int? max, int length = 120}) =>
        TextFormField(
            decoration: InputDecoration(labelText: label),
            maxLength: min == null ? length : null,
            keyboardType: min == null ? TextInputType.text : TextInputType.number,
            validator: (v) {
              final n = int.tryParse(v ?? '');
              if (min != null)
                return n == null || n < min || n > max! ? 'Enter a valid amount' : null;
              return (v ?? '').trim().length < (key == 'evidence' ? 10 : 2) ? 'Required' : null;
            },
            onSaved: (v) => values[key] = min == null ? v!.trim() : int.parse(v!));
    return AlertDialog(
        title: const Text('New field assessment'),
        content: SingleChildScrollView(
            child: Form(
                key: form,
                child: SizedBox(
                    width: 460,
                    child: Column(mainAxisSize: MainAxisSize.min, children: [
                      DropdownButtonFormField<String>(
                          isExpanded: true,
                          initialValue: 'Maseru',
                          decoration: const InputDecoration(labelText: 'Campus'),
                          items: [
                            for (final c in [
                              "Maseru",
                              "Hlotse",
                              "Maputsoe",
                              "Teyateyaneng",
                              "Botha-Bothe",
                              "Mafeteng",
                              "Mohale's Hoek",
                              "Quthing",
                              "Qacha's Nek",
                              "Thaba-Tseka",
                              "Mokhotlong"
                            ])
                              DropdownMenuItem(value: c, child: Text(c))
                          ],
                          onChanged: (v) => values['campus'] = v),
                      field('site_name', 'Site name'),
                      field('monthly_rent', 'Monthly rent (M)', min: 0, max: 1000000),
                      field('monthly_other_cost', 'Other monthly costs (M)',
                          min: 0, max: 1000000),
                      field('capacity', 'Student capacity', min: 1, max: 10000),
                      field('transport_score', 'Transport score (1 poor – 5 excellent)',
                          min: 1, max: 5),
                      field('evidence', 'Evidence / quotation reference', length: 1000),
                      TextFormField(
                          decoration:
                              const InputDecoration(labelText: 'Observation date (YYYY-MM-DD)'),
                          validator: (v) {
                            final t = v ?? '';
                            final date = DateTime.tryParse(t);
                            return date == null || date.toIso8601String().substring(0, 10) != t
                                ? 'Enter a valid date'
                                : null;
                          },
                          onSaved: (v) => values['observed_on'] = v),
                    ])))),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(
              onPressed: () {
                if (form.currentState!.validate()) {
                  form.currentState!.save();
                  Navigator.pop(context, values);
                }
              },
              child: const Text('Save assessment')),
        ]);
  }
}

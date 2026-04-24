import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { Transcription } from '../../types';

const Transcriptions: React.FC = () => {
  const [transcriptions, setTranscriptions] = useState<Transcription[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [filters, setFilters] = useState({
    status: '',
    source_type: '',
    from_cache: '',
    date_from: '',
    date_to: ''
  });

  const fetchTranscriptions = async (page: number = 1) => {
    try {
      setLoading(true);
      const data = await adminApi.getTranscriptions({
        page,
        limit: 10,
        status: filters.status,
        source_type: filters.source_type,
        from_cache: filters.from_cache,
        date_from: filters.date_from,
        date_to: filters.date_to,
      });

      setTranscriptions(data.transcriptions);
      setTotalPages(data.pages);
      setError(null);
    } catch (err) {
      setError('Failed to load transcriptions');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchTranscriptions(currentPage);

    // Poll every 15 seconds
    const interval = setInterval(() => {
      fetchTranscriptions(currentPage);
    }, 15000);

    return () => clearInterval(interval);
  }, [currentPage, filters]);

  const handleFilterChange = (field: string, value: string) => {
    setFilters({
      ...filters,
      [field]: value
    });
    setCurrentPage(1); // Reset to first page when filters change
  };

  const handleApplyFilters = () => {
    setCurrentPage(1);
    fetchTranscriptions(1);
  };

  const handleResetFilters = () => {
    setFilters({
      status: '',
      source_type: '',
      from_cache: '',
      date_from: '',
      date_to: ''
    });
    setCurrentPage(1);
  };

  const handlePageChange = (newPage: number) => {
    if (newPage >= 1 && newPage <= totalPages) {
      setCurrentPage(newPage);
    }
  };

  const getStatusColor = (status: string) => {
    switch (status.toLowerCase()) {
      case 'completed':
        return 'bg-success-container text-on-success-container';
      case 'failed':
        return 'bg-error-container text-on-error-container';
      case 'processing':
        return 'bg-warning-container text-on-warning-container';
      case 'pending':
        return 'bg-info-container text-on-info-container';
      default:
        return 'bg-surface-variant text-on-surface-variant';
    }
  };

  if (loading && transcriptions.length === 0) {
    return (
      <div className="h-64 flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-error-container text-on-error-container p-4 rounded-lg">
        {error}
      </div>
    );
  }

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Transcription Management</h1>

      {/* Filters */}
      <div className="bg-surface rounded-lg shadow p-4 mb-6">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4 mb-4">
          <div>
            <label className="block text-sm font-medium text-on-surface mb-1">Status</label>
            <select
              value={filters.status}
              onChange={(e) => handleFilterChange('status', e.target.value)}
              className="w-full px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
            >
              <option value="">All Statuses</option>
              <option value="pending">Pending</option>
              <option value="processing">Processing</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-on-surface mb-1">Source Type</label>
            <select
              value={filters.source_type}
              onChange={(e) => handleFilterChange('source_type', e.target.value)}
              className="w-full px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
            >
              <option value="">All Types</option>
              <option value="youtube">YouTube</option>
              <option value="file">File Upload</option>
              <option value="vimeo">Vimeo</option>
              <option value="url">URL</option>
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-on-surface mb-1">From Cache</label>
            <select
              value={filters.from_cache}
              onChange={(e) => handleFilterChange('from_cache', e.target.value)}
              className="w-full px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
            >
              <option value="">All</option>
              <option value="true">Yes</option>
              <option value="false">No</option>
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-on-surface mb-1">Date From</label>
            <input
              type="date"
              value={filters.date_from}
              onChange={(e) => handleFilterChange('date_from', e.target.value)}
              className="w-full px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-on-surface mb-1">Date To</label>
            <input
              type="date"
              value={filters.date_to}
              onChange={(e) => handleFilterChange('date_to', e.target.value)}
              className="w-full px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>
        </div>

        <div className="flex justify-end space-x-2">
          <button
            onClick={handleResetFilters}
            className="px-4 py-2 border border-outline rounded-md text-on-surface hover:bg-surface-variant"
          >
            Reset
          </button>
          <button
            onClick={handleApplyFilters}
            className="px-4 py-2 bg-primary text-on-primary rounded-md hover:bg-primary-hover"
          >
            Apply Filters
          </button>
        </div>
      </div>

      {/* Transcriptions Table */}
      <div className="bg-surface rounded-lg shadow overflow-hidden transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-outline">
            <thead className="bg-surface-variant">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">ID</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">User</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Source</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Status</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Duration</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Tokens</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Cache</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Created</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline">
              {transcriptions.map((transcription) => (
                <tr key={transcription.id} className="hover:bg-surface-variant">
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {transcription.id.substring(0, 8)}...
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {transcription.user_email}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <div className="text-sm font-medium">{transcription.source_name}</div>
                    <div className="text-xs text-on-surface-variant capitalize">
                      {transcription.source_type}
                    </div>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className={`px-2 py-1 text-xs rounded-full ${getStatusColor(transcription.status)}`}>
                      {transcription.status}
                    </span>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {transcription.duration_seconds > 0
                      ? `${Math.floor(transcription.duration_seconds / 60)}m ${Math.floor(transcription.duration_seconds % 60)}s`
                      : 'N/A'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {transcription.groq_tokens.toLocaleString()}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {transcription.from_cache ? (
                      <span className="px-2 py-1 text-xs rounded-full bg-success-container text-on-success-container">
                        Yes
                      </span>
                    ) : (
                      <span className="px-2 py-1 text-xs rounded-full bg-surface-variant text-on-surface-variant">
                        No
                      </span>
                    )}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {new Date(transcription.created_at * 1000).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="px-6 py-4 flex items-center justify-between border-t border-outline">
            <div className="text-sm text-on-surface-variant">
              Page {currentPage} of {totalPages}
            </div>
            <div className="flex space-x-2">
              <button
                onClick={() => handlePageChange(currentPage - 1)}
                disabled={currentPage === 1}
                className="px-3 py-1 rounded border border-outline disabled:opacity-50"
              >
                Previous
              </button>
              <button
                onClick={() => handlePageChange(currentPage + 1)}
                disabled={currentPage === totalPages}
                className="px-3 py-1 rounded border border-outline disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default Transcriptions;